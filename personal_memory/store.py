import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from datetime import date, datetime, timezone
from uuid import uuid4

from . import index, preferences, topics


class Problem(Exception):
    def __init__(self, status, message, *, code=None, fields=()):
        super().__init__(message)
        self.status = status
        self.issue = {"code": code, "fields": list(fields)} if code is not None else None


KINDS = {"skill", "goal", "time", "constraint", "experience", "decision", "preference", "unclassified", "background", "exercise", "knowledge", "task"}
SUBJECTS = {"self", "other", "assistant", "reference"}
FIELDS = {"text", "topic", "subject", "kind", "readers", "occurred_on", "valid_until", "fact_key", "topic_id", "method"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    app TEXT NOT NULL,
    source_id TEXT NOT NULL,
    fingerprint TEXT,
    text TEXT,
    method TEXT,
    topic TEXT,
    subject TEXT,
    kind TEXT,
    fact_key TEXT,
    readers TEXT NOT NULL,
    occurred_on TEXT,
    valid_until TEXT,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    deleted INTEGER NOT NULL DEFAULT 0,
    superseded_by TEXT,
    UNIQUE (user_id, app, source_id)
);
CREATE INDEX IF NOT EXISTS memories_user ON memories(user_id, deleted);
"""


def string(data, key, maximum, default=None):
    value = data.get(key, default)
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        code = "required_field" if key not in data and default is None else "invalid_value"
        raise Problem(400, f"{key} must be a non-empty string up to {maximum} characters", code=code, fields=(key,))
    return value.strip()


def choice(data, key, options, default):
    value = string(data, key, 32, default)
    if value not in options:
        raise Problem(400, f"invalid {key}", code="invalid_value", fields=(key,))
    return value


def fact_name(value, field="fact_key"):
    if not isinstance(value, str) or len(value) > 80 or not re.fullmatch(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", value):
        raise Problem(400, "fact labels must be lower-case identifiers of up to 80 characters",
                      code="invalid_value", fields=(field,))
    return value


def day(data, key, optional=False):
    if optional and data.get(key) is None:
        return None
    try:
        value = string(data, key, 10)
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return value
    except (ValueError, Problem):
        pass
    code = "required_field" if key not in data else "invalid_date"
    raise Problem(400, f"{key} must be YYYY-MM-DD", code=code, fields=(key,))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def public(row):
    result = dict(row)
    for field in ("user_id", "fingerprint", "deleted", "topic_key", "preference_key"):
        result.pop(field, None)
    result["readers"] = json.loads(result["readers"])
    result["superseded"] = result.pop("superseded_by") is not None
    if result.get("method") is None:
        result.pop("method", None)
    return result


def allowed(row, client):
    return client["role"] == "owner" or client["app"] == row["app"] or client["app"] in json.loads(row["readers"])


class Store:
    def __init__(self, path, clients, vectorizer=None):
        self.path = path
        self.clients = clients
        self.vectorizer = vectorizer
        with self.connection() as db:
            db.executescript(SCHEMA)
        with self.connection(write=True) as db:
            columns = {row["name"] for row in db.execute("PRAGMA table_info(memories)")}
            if "fact_key" not in columns:
                db.execute("ALTER TABLE memories ADD COLUMN fact_key TEXT")
            if "superseded_by" not in columns:
                db.execute("ALTER TABLE memories ADD COLUMN superseded_by TEXT")
            if "method" not in columns:
                db.execute("ALTER TABLE memories ADD COLUMN method TEXT")
            from . import task_retention
            task_retention.initialize_store(db)
            from . import retention_exchange
            retention_exchange.initialize(db)
            topics.initialize(db, columns)
            index.initialize(db)
            preferences.initialize(db)
            index.initialize_vectors(db)
            if self.vectorizer is not None:
                index.backfill_vectors(db, self.vectorizer)

    @contextmanager
    def connection(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete = ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db

    def apps_for(self, user):
        return {client["app"] for client in self.clients.values() if client["user"] == user}

    def clean(self, data, user):
        readers = data.get("readers", [])
        apps = self.apps_for(user) if readers else set()
        if (not isinstance(readers, list) or len(readers) > 100
                or any(not isinstance(app, str) or app not in apps for app in readers)):
            raise Problem(400, "readers must name configured apps for this user",
                          code="invalid_value", fields=("readers",))
        fact = data.get("fact_key")
        record = {
            "text": string(data, "text", 8000),
            "method": string(data, "method", 300) if data.get("method") is not None else None,
            "fact_key": fact_name(fact) if fact is not None else None,
            "topic": string(data, "topic", 150) if "topic" in data else None,
            "subject": choice(data, "subject", SUBJECTS, None),
            "kind": choice(data, "kind", KINDS, "unclassified"),
            "readers": json.dumps(sorted(set(readers)), ensure_ascii=False),
            "occurred_on": day(data, "occurred_on"),
            "valid_until": day(data, "valid_until", optional=True),
        }
        if record["kind"] == "knowledge" and record["subject"] != "reference":
            raise Problem(400, "knowledge must be a reference", code="conflicting_fields", fields=("kind","subject"))
        if record["valid_until"] and record["valid_until"] < record["occurred_on"]:
            raise Problem(400, "valid_until precedes occurred_on", code="invalid_range",
                          fields=("occurred_on", "valid_until"))
        record["preference_key"] = preferences.identity(record)
        return record

    def topic_for_id(self, db, user, topic_id):
        topic = topics.by_id(db, user, topic_id)
        if topic is None:
            raise Problem(404, "topic not found")
        return topic

    def register_topic(self, client, data):
        if data.keys() != {"name"}:
            raise Problem(400, "send only the topic name")
        with self.connection(write=True) as db:
            return topics.ensure(db, client["user"], string(data, "name", 150))

    def list_topics(self, client):
        with self.connection() as db:
            return topics.names(db, client["user"])

    def drop_topic(self, client, topic_id):
        user = client["user"]
        with self.connection(write=True) as db:
            self.topic_for_id(db, user, topic_id)
            if db.execute("SELECT 1 FROM memories WHERE user_id=? AND topic_id=? AND deleted=0 LIMIT 1",
                          (user, topic_id)).fetchone():
                raise Problem(409, "topic still contains memories")
            db.execute("DELETE FROM memory_topic_names WHERE user_id=? AND topic_id=?", (user, topic_id))
            db.execute("DELETE FROM memory_topics WHERE user_id=? AND id=?", (user, topic_id))
            return {"id": topic_id, "deleted": True}

    def edit_alias(self, client, topic_id, data, remove=False):
        if data.keys() != {"name"}:
            raise Problem(400, "send only the alias name")
        name = string(data, "name", 150)
        user = client["user"]
        with self.connection(write=True) as db:
            topic = self.topic_for_id(db, user, topic_id)
            existing = topics.by_name(db, user, name)
            if existing and existing["id"] != topic_id:
                raise Problem(409, "name already belongs to another topic")
            if remove:
                if topic["name"].casefold() == name.casefold():
                    raise Problem(409, "the canonical topic name cannot be removed as an alias")
                db.execute("DELETE FROM memory_topic_names WHERE user_id=? AND name_key=? AND topic_id=?",
                           (user, name.casefold(), topic_id))
                return False, {"removed": existing is not None}
            if not existing:
                topics.add_name(db, user, topic_id, name)
            return not existing, {"topic_id": topic_id, "name": name}

    def query_topic(self, data, client):
        if not data.keys() & {"topic", "topic_id"}:
            return data, None
        user = client["user"]
        with self.connection() as db:
            if "topic_id" in data:
                if "topic" in data:
                    raise Problem(400, "use either topic or topic_id", code="conflicting_fields",
                                  fields=("topic", "topic_id"))
                topic_id = string(data, "topic_id", 64)
                topic = self.topic_for_id(db, user, topic_id)
                result = dict(data)
                del result["topic_id"]
                result["topic"] = topic["name"]
                return result, topic_id
            if "topic" in data:
                found = topics.by_name(db, user, string(data, "topic", 150))
                if found:
                    return {**data, "topic": found["name"]}, found["id"]
            return data, None

    def resolve_write_topic(self, db, user, data, record):
        name = record["topic"]
        if "topic_id" in data:
            topic = self.topic_for_id(db, user, string(data, "topic_id", 64))
            if name:
                alias = topics.by_name(db, user, name)
                if not alias or alias["id"] != topic["id"]:
                    raise Problem(400, "topic and topic_id refer to different topics", code="conflicting_fields",
                                  fields=("topic", "topic_id"))
            return topic
        if name is None:
            raise Problem(400, "topic or topic_id required", code="required_field", fields=("topic", "topic_id"))
        return topics.ensure(db, user, name)[1]

    def mark_superseded(self, db, client, replaces, replacement, *, validate_new=None):
        old = db.execute("SELECT * FROM memories WHERE user_id=? AND id=? AND deleted=0",
                         (client["user"], replaces["id"])).fetchone()
        if old is None or (client["role"] != "owner" and old["app"] != client["app"]):
            raise Problem(404, "memory to replace not found", code="not_found", fields=("replaces",))
        if old["superseded_by"] is not None or old["version"] != replaces["version"]:
            raise Problem(409, "memory to replace has changed", code="version_conflict", fields=("replaces",))
        if (old["topic_id"] != replacement["topic_id"] or old["fact_key"] != replacement["fact_key"]
                or old["subject"] != "self"):
            raise Problem(400, "replacement must refer to the same personal fact and topic",
                          code="conflicting_fields", fields=("replaces", "subject", "fact_key", "topic", "topic_id"))
        if replacement["valid_until"] and replacement["valid_until"] < date.today().isoformat():
            raise Problem(400, "replacement has already expired", code="invalid_range", fields=("valid_until",))
        if replacement["occurred_on"] < old["occurred_on"] or replacement["occurred_on"] > date.today().isoformat():
            raise Problem(409, "更新日期不能早于原记录或晚于今天", code="date_conflict", fields=("occurred_on",))
        if validate_new is not None:
            validate_new(replacement, old)
        if old["kind"] == "preference" or replacement["kind"] == "preference":
            if old["kind"] != replacement["kind"] or replacement["valid_until"]:
                raise Problem(400, "临时偏好请直接写入并填写有效期，不能永久替换原偏好",
                              code="conflicting_fields", fields=("replaces","kind","valid_until"))
        db.execute("UPDATE memories SET superseded_by=?, updated_at=?, version=version+1 WHERE id=?",
                   (replacement["id"], replacement["updated_at"], old["id"]))

    def create(self, data, client, *, transaction=None, validate_new=None):
        unknown_fields = data.keys() - (FIELDS | {"source_id", "replaces"})
        if unknown_fields:
            raise Problem(400, "unknown memory field", code="unknown_field", fields=sorted(unknown_fields))
        record = self.clean(data, client["user"])
        key = (client["user"], client["app"], string(data, "source_id", 200))
        fingerprint_fields = dict(record)
        # A new phrasing of a derived search hint does not change the source observation.
        del fingerprint_fields["method"], fingerprint_fields["preference_key"]
        if "topic_id" in data:
            fingerprint_fields["topic_id"] = string(data, "topic_id", 64)
            if record["topic"] is None:
                del fingerprint_fields["topic"]
        elif record["topic"] is None:
            raise Problem(400, "topic or topic_id required", code="required_field", fields=("topic", "topic_id"))
        if record["fact_key"] is None:
            # Keep existing source fingerprints valid after adding this optional field.
            del fingerprint_fields["fact_key"]
        replaces = None
        if "replaces" in data:
            ref = data["replaces"]
            if (not isinstance(ref, dict) or ref.keys() != {"id", "version"}
                    or type(ref["version"]) is not int or ref["version"] < 1
                    or not isinstance(ref["id"], str) or not ref["id"].strip() or len(ref["id"]) > 64):
                raise Problem(400, "replaces must contain a memory ID and positive integer version",
                              code="invalid_value", fields=("replaces",))
            if record["fact_key"] is None or record["subject"] != "self":
                raise Problem(400, "replacement requires a personal fact", code="conflicting_fields",
                              fields=("replaces", "fact_key", "subject"))
            replaces = {"id": ref["id"].strip(), "version": ref["version"]}
            fingerprint_fields["replaces"] = replaces
        fingerprint = hashlib.sha256(
            json.dumps(fingerprint_fields, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        with (self.connection(write=True) if transaction is None else nullcontext(transaction)) as db:
            old = db.execute(
                "SELECT * FROM memories WHERE user_id=? AND app=? AND source_id=?", key
            ).fetchone()
            if old:
                if old["deleted"] or old["fingerprint"] != fingerprint:
                    raise Problem(409, "source ID already used")
                return False, public(old)
            # Validate new writes after replay handling. Replacement targets are checked first.
            if validate_new is not None and replaces is None:
                validate_new(record, None)
            if record["preference_key"] and record["kind"] == "unclassified":
                record["kind"] = "preference"
            resolved = self.resolve_write_topic(db, client["user"], data, record)
            record.update(topic=resolved["name"], topic_id=resolved["id"])
            record.update(id=uuid4().hex, user_id=key[0], app=key[1], source_id=key[2],
                          fingerprint=fingerprint, updated_at=now())
            record["superseded_by"] = None
            if replaces is not None:
                self.mark_superseded(db, client, replaces, record, validate_new=validate_new)
            if record["preference_key"] and record["occurred_on"] > date.today().isoformat():
                raise Problem(400, "偏好的发生日期不能晚于今天", code="invalid_range", fields=("occurred_on",))
            preferences.archive(db, client, record, reversible=replaces is None)
            if replaces and record["superseded_by"]:
                raise Problem(409, "已有较新的偏好", code="version_conflict", fields=("replaces",))
            db.execute("""
                INSERT INTO memories (id,user_id,app,source_id,fingerprint,text,method,topic,topic_id,subject,kind,fact_key,
                                      readers,occurred_on,valid_until,updated_at,preference_key,superseded_by)
                VALUES (:id,:user_id,:app,:source_id,:fingerprint,:text,:method,:topic,:topic_id,:subject,:kind,:fact_key,
                        :readers,:occurred_on,:valid_until,:updated_at,:preference_key,:superseded_by)
            """, record)
            index.project(db, record["id"], client["user"], record)
            index.update_vector(db, record["id"], record, self.vectorizer)
            return True, self.get(record["id"], client, db)

    def get(self, item_id, client, db=None):
        if db is None:
            with self.connection() as db:
                return self.get(item_id, client, db)
        row = db.execute(
            "SELECT * FROM memories WHERE id=? AND user_id=? AND deleted=0", (item_id, client["user"])
        ).fetchone()
        if row is None or not allowed(row, client):
            raise Problem(404, "memory not found")
        return public(row)

    def list(self, client, active=False):
        current = preferences.current(client)
        params = dict(user=client["user"], app=client["app"], day=date.today().isoformat())
        statement = f"""SELECT m.*, NOT {current} AS shadowed FROM memories m
                        WHERE m.user_id=:user AND m.deleted=0 AND {preferences.visibility("m", client)}"""
        if active:
            statement += " AND superseded_by IS NULL AND (valid_until IS NULL OR valid_until>=:day) AND NOT EXISTS (SELECT 1 FROM memory_task_only rt WHERE rt.memory_id=m.id AND rt.inactive=1) AND " + current
        statement += " ORDER BY occurred_on DESC, updated_at DESC, id"
        with self.connection() as db:
            records = []
            for row in db.execute(statement, params):
                item = public(row)
                if item.pop("shadowed") and not item["superseded"]:
                    item["shadowed"] = True
                records.append(item)
            return records

    def coverage_records(self, client, topic, kinds, facts, *, topic_id=None):
        with self.connection() as db:
            rows = index.coverage_rows(db, client, date.today().isoformat(), topic, kinds, facts, topic_id)
            return [public(row) for row in rows]

    def semantic_records(self, client, topic, query, *, topic_id=None, search_field="text"):
        with self.connection() as db:
            rows = index.semantic_rows(db, client, date.today().isoformat(), topic, query, topic_id, search_field)
            return [public(row) for row in rows]

    def indexed_records(self, client, topic, query, kinds, limit, strategy, threshold, *, topic_id=None,
                        search_field="text"):
        today = date.today().isoformat()
        # Leave room for evidence ranking even for a one-result request.
        limit = max(limit, 20)
        vectors = {}
        query_vector = self.vectorizer.embed_query(query) if strategy != "keyword" else None
        with self.connection() as db:
            db.execute("BEGIN")
            rows = {}
            if strategy != "semantic":
                rows.update((row["id"], public(row)) for row in
                            index.keyword_candidates(db, client, today, topic, query, kinds, limit, topic_id, search_field))
            if query_vector is not None:
                index.vector_distance(db)
                for raw in index.vector_candidates(db, client, today, topic, query_vector,
                                                   self.vectorizer.database_id, kinds, limit, threshold, topic_id,
                                                   search_field):
                    row = public(raw)
                    vectors[row["id"]] = row.pop("similarity")
                    rows.setdefault(row["id"], row)
        ordered = sorted(rows.values(), key=lambda row: row["id"])
        ordered.sort(key=lambda row: (row["occurred_on"], row["updated_at"]), reverse=True)
        return ordered, vectors

    def edit(self, item_id, data, client, delete=False):
        version = data.get("version")
        if type(version) is not int or version < 1:
            raise Problem(400, "version must be a positive integer")
        changes = data.keys() - {"version"}
        if (delete and changes) or (not delete and (not changes or changes - FIELDS)):
            raise Problem(400, "invalid update fields")
        with self.connection(write=True) as db:
            old = self.get(item_id, client, db)
            if old["version"] != version:
                raise Problem(409, "memory version changed")
            if delete:
                db.execute("""
                    UPDATE memories SET deleted=1, text=NULL, method=NULL, topic=NULL, subject=NULL, kind=NULL, fact_key=NULL, preference_key=NULL, topic_key=NULL, topic_id=NULL,
                        readers='[]', fingerprint=NULL, occurred_on=NULL, valid_until=NULL, superseded_by=NULL,
                        updated_at=?, version=version+1 WHERE id=?
                """, (now(), item_id))
                index.clear_projection(db, item_id)
                index.update_vector(db, item_id, old, None)
                return {"id": item_id, "deleted": True}
            if "readers" not in data:
                old["readers"] = sorted(set(old["readers"]) & self.apps_for(client["user"]))
            payload = {**old, **data}
            if "topic_id" in changes and "topic" not in changes:
                del payload["topic"]
            if "topic" in changes and "topic_id" not in changes:
                del payload["topic_id"]
            new = self.clean(payload, client["user"])
            if "method" not in changes and new["text"] != old["text"]:
                new["method"] = None
            if changes & {"topic", "topic_id"}:
                topic = self.resolve_write_topic(db, client["user"], payload, new)
                new.update(topic=topic["name"], topic_id=topic["id"])
            else:
                new["topic_id"] = old["topic_id"]
            new.update(id=item_id, updated_at=now())
            if new["preference_key"] and not old["superseded"]:
                if new["occurred_on"] > date.today().isoformat():
                    raise Problem(400, "偏好的发生日期不能晚于今天", code="invalid_range", fields=("occurred_on",))
                if (new["topic_id"], new["preference_key"], new["valid_until"]) != (
                        old["topic_id"], preferences.identity(old), old["valid_until"]):
                    if not new["valid_until"] and db.execute("""SELECT 1 FROM memories
                          WHERE user_id=? AND topic_id=? AND preference_key=? AND id<>?
                          AND deleted=0 AND superseded_by IS NULL AND valid_until IS NULL LIMIT 1""",
                          (client["user"],new["topic_id"],new["preference_key"],item_id)).fetchone():
                        raise Problem(409, "已有这项偏好。请编辑原记录或新建一条记录来更新它。",
                                      code="preference_conflict", fields=("fact_key",))
            db.execute("""
                UPDATE memories SET text=:text, method=:method, topic=:topic, topic_id=:topic_id, subject=:subject, kind=:kind,
                    readers=:readers, occurred_on=:occurred_on, valid_until=:valid_until, fact_key=:fact_key, preference_key=:preference_key,
                    updated_at=:updated_at, version=version+1 WHERE id=:id
            """, new)
            index.project(db, item_id, client["user"], new, replace=True)
            if any(new[field] != old.get(field) for field in ("text", "method", "topic", "subject")):
                index.update_vector(db, item_id, new, self.vectorizer)
            return self.get(item_id, client, db)
