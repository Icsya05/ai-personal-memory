import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from uuid import uuid4

from . import index


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


KINDS = {"skill", "goal", "time", "constraint", "experience", "decision", "preference", "unclassified"}
SUBJECTS = {"self", "other", "assistant"}
FIELDS = {"text", "topic", "subject", "kind", "readers", "occurred_on", "valid_until", "fact_key"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    app TEXT NOT NULL,
    source_id TEXT NOT NULL,
    fingerprint TEXT,
    text TEXT,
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
    UNIQUE (user_id, app, source_id)
);
CREATE INDEX IF NOT EXISTS memories_user ON memories(user_id, deleted);
"""


def string(data, key, maximum, default=None):
    value = data.get(key, default)
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise Problem(400, f"{key} must be a non-empty string up to {maximum} characters")
    return value.strip()


def choice(data, key, options, default):
    value = string(data, key, 32, default)
    if value not in options:
        raise Problem(400, f"invalid {key}")
    return value


def fact_name(value):
    if not isinstance(value, str) or len(value) > 80 or not re.fullmatch(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", value):
        raise Problem(400, "fact labels must be lower-case identifiers of up to 80 characters")
    return value


def day(data, key, optional=False):
    if optional and data.get(key) is None:
        return None
    try:
        value = string(data, key, 10)
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return value
    except ValueError:
        pass
    raise Problem(400, f"{key} must be YYYY-MM-DD")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def public(row):
    result = dict(row)
    for field in ("user_id", "fingerprint", "deleted", "topic_key"):
        result.pop(field, None)
    result["readers"] = json.loads(result["readers"])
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
            index.initialize(db)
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
        apps = self.apps_for(user)
        if (not isinstance(readers, list) or len(readers) > 100
                or any(not isinstance(app, str) or app not in apps for app in readers)):
            raise Problem(400, "readers must name configured apps for this user")
        fact = data.get("fact_key")
        record = {
            "text": string(data, "text", 8000),
            "fact_key": fact_name(fact) if fact is not None else None,
            "topic": string(data, "topic", 150),
            "subject": choice(data, "subject", SUBJECTS, None),
            "kind": choice(data, "kind", KINDS, "unclassified"),
            "readers": json.dumps(sorted(set(readers)), ensure_ascii=False),
            "occurred_on": day(data, "occurred_on"),
            "valid_until": day(data, "valid_until", optional=True),
        }
        if record["valid_until"] and record["valid_until"] < record["occurred_on"]:
            raise Problem(400, "valid_until precedes occurred_on")
        return record

    def create(self, data, client):
        if data.keys() - (FIELDS | {"source_id"}):
            raise Problem(400, "unknown memory field")
        record = self.clean(data, client["user"])
        key = (client["user"], client["app"], string(data, "source_id", 200))
        fingerprint_fields = dict(record)
        if record["fact_key"] is None:
            # Keep existing source fingerprints valid after adding this optional field.
            del fingerprint_fields["fact_key"]
        fingerprint = hashlib.sha256(
            json.dumps(fingerprint_fields, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        with self.connection(write=True) as db:
            old = db.execute(
                "SELECT * FROM memories WHERE user_id=? AND app=? AND source_id=?", key
            ).fetchone()
            if old:
                if old["deleted"] or old["fingerprint"] != fingerprint:
                    raise Problem(409, "source ID already used")
                return False, public(old)
            record.update(id=uuid4().hex, user_id=key[0], app=key[1], source_id=key[2],
                          fingerprint=fingerprint, updated_at=now())
            db.execute("""
                INSERT INTO memories (id,user_id,app,source_id,fingerprint,text,topic,subject,kind,fact_key,
                                      readers,occurred_on,valid_until,updated_at)
                VALUES (:id,:user_id,:app,:source_id,:fingerprint,:text,:topic,:subject,:kind,:fact_key,
                        :readers,:occurred_on,:valid_until,:updated_at)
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
        statement = "SELECT * FROM memories WHERE user_id=? AND deleted=0"
        params = [client["user"]]
        if active:
            statement += " AND (valid_until IS NULL OR valid_until>=?)"
            params.append(date.today().isoformat())
        statement += " ORDER BY occurred_on DESC, updated_at DESC, id"
        with self.connection() as db:
            return [public(row) for row in db.execute(statement, params) if allowed(row, client)]

    def coverage_records(self, client, topic, kinds, facts):
        with self.connection() as db:
            rows = index.coverage_rows(db, client, date.today().isoformat(), topic, kinds, facts)
            return [public(row) for row in rows]

    def indexed_records(self, client, topic, query, kinds, limit, strategy, threshold):
        today = date.today().isoformat()
        vectors = {}
        query_vector = self.vectorizer.embed_query(query) if strategy != "keyword" else None
        with self.connection() as db:
            db.execute("BEGIN")
            rows = {}
            if strategy != "semantic":
                rows.update((row["id"], public(row)) for row in
                            index.keyword_candidates(db, client, today, topic, query, kinds, limit))
            if query_vector is not None:
                index.vector_distance(db)
                for raw in index.vector_candidates(db, client, today, topic, query_vector,
                                                   self.vectorizer.database_id, kinds, limit, threshold):
                    row = public(raw)
                    vectors[row["id"]] = row.pop("similarity")
                    rows[row["id"]] = row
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
                    UPDATE memories SET deleted=1, text=NULL, topic=NULL, subject=NULL, kind=NULL, fact_key=NULL, topic_key=NULL,
                        readers='[]', fingerprint=NULL, occurred_on=NULL, valid_until=NULL,
                        updated_at=?, version=version+1 WHERE id=?
                """, (now(), item_id))
                index.clear_projection(db, item_id)
                index.update_vector(db, item_id, old, None)
                return {"id": item_id, "deleted": True}
            if "readers" not in data:
                old["readers"] = sorted(set(old["readers"]) & self.apps_for(client["user"]))
            new = self.clean({**old, **data}, client["user"])
            new.update(id=item_id, updated_at=now())
            db.execute("""
                UPDATE memories SET text=:text, topic=:topic, subject=:subject, kind=:kind,
                    readers=:readers, occurred_on=:occurred_on, valid_until=:valid_until, fact_key=:fact_key,
                    updated_at=:updated_at, version=version+1 WHERE id=:id
            """, new)
            index.project(db, item_id, client["user"], new, replace=True)
            if any(new[field] != old[field] for field in ("text", "topic", "subject")):
                index.update_vector(db, item_id, new, self.vectorizer)
            return self.get(item_id, client, db)
