"""SQLite projections for scoped lookup and keyword candidate selection."""
import json
import re
import sqlite3

from . import context, preferences


NAMED_TOPICS = """
    SELECT DISTINCT topic_id FROM memory_topic_names
    WHERE user_id=:user AND instr(:query, name_key)>0
"""
VECTOR_TABLES = {"text": "memory_vectors", "method": "memory_method_vectors"}
METHOD_TERM_PREFIX = "method:"


def terms(text):
    pieces = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text.casefold())
    return {part[i:i+2] for part in pieces for i in range(max(1, len(part)-1))}


def required_text_terms(query):
    # One complete two-character word is useful. A lone fragment of a long query isn't.
    return 1 if re.fullmatch(r"[\u3400-\u9fff]{2}", query.strip()) else 2


def required_method_terms(query_terms):
    return 1 if len(query_terms) == 1 else 2


def method_terms(method):
    for term in terms(method):
        yield METHOD_TERM_PREFIX + term
    for label in context.patterns(method):
        yield "pattern:" + label


def upgrade_methods(db):
    db.execute("""CREATE INDEX IF NOT EXISTS profile_lookup ON memories
                  (user_id,topic_id,kind,fact_key,occurred_on) WHERE deleted=0""")
    db.execute("CREATE TABLE IF NOT EXISTS method_patterns_v1 (version INTEGER PRIMARY KEY)")
    # Claim the upgrade in the same transaction as its projections.
    if not db.execute("INSERT OR IGNORE INTO method_patterns_v1 VALUES (2)").rowcount:
        return
    for row in db.execute("SELECT user_id,id,method FROM memories WHERE deleted=0 AND subject='self' AND method IS NOT NULL"):
        db.executemany("INSERT OR IGNORE INTO memory_terms VALUES (?,?,?,?)",
                       ((row["user_id"],"pattern:"+label,row["id"],4) for label in context.patterns(row["method"])))


def initialize(db):
    columns = {row["name"] for row in db.execute("PRAGMA table_info(memories)")}
    if "topic_key" in columns:
        upgrade_methods(db)
        return
    db.execute("ALTER TABLE memories ADD COLUMN topic_key TEXT")
    db.execute("""CREATE INDEX memories_scope ON memories
               (user_id, deleted, subject, topic_key, kind, fact_key)""")
    db.execute("""CREATE INDEX memories_facts ON memories
               (user_id, deleted, subject, topic_key, fact_key)""")
    db.execute("""CREATE TABLE memory_readers (
        memory_id TEXT NOT NULL, app TEXT NOT NULL, PRIMARY KEY (memory_id, app)
    )""")
    db.execute("""CREATE TABLE memory_terms (
        user_id TEXT NOT NULL, term TEXT NOT NULL, memory_id TEXT NOT NULL, weight INTEGER NOT NULL,
        PRIMARY KEY (user_id, term, memory_id)
    )""")
    db.execute("CREATE INDEX terms_memory ON memory_terms(memory_id)")
    upgrade_methods(db)
    for row in db.execute("SELECT * FROM memories WHERE deleted=0").fetchall():
        project(db, row["id"], row["user_id"], row)


def clear_projection(db, item_id):
    db.execute("DELETE FROM memory_readers WHERE memory_id=?", (item_id,))
    db.execute("DELETE FROM memory_terms WHERE memory_id=?", (item_id,))


def project(db, item_id, user, data, replace=False):
    if replace:
        clear_projection(db, item_id)
    topic = data["topic"].casefold()
    db.execute("UPDATE memories SET topic_key=? WHERE id=?", (topic, item_id))
    db.executemany("INSERT INTO memory_readers(memory_id,app) VALUES (?,?)",
                   [(item_id, app) for app in json.loads(data["readers"])])
    if data["subject"] == "self":
        in_topic = terms(topic)
        in_text = terms(data["text"])
        db.executemany("INSERT INTO memory_terms VALUES (?,?,?,?)", [
            (user, term, item_id, 3 * (term in in_topic) + (term in in_text))
            for term in sorted(in_topic | in_text)
        ])
        if data["method"]:
            db.executemany("INSERT INTO memory_terms VALUES (?,?,?,?)", (
                (user, term, item_id, 4 if term.startswith("pattern:") else 1) for term in method_terms(data["method"])
            ))


def scope(client, day, topic, topic_id=None, *, include_task_history=False):
    conditions = ["m.user_id=:user", "m.deleted=0", "m.occurred_on<=:day", "m.subject='self'", "m.superseded_by IS NULL",
                  "(m.valid_until IS NULL OR m.valid_until>=:day)"]
    if not (include_task_history and client["role"]=="owner"):
        conditions.append("NOT EXISTS (SELECT 1 FROM memory_task_only rt WHERE rt.memory_id=m.id AND rt.inactive=1)")
    params = {"user": client["user"], "day": day}
    # This scope only applies to indexed searches for current self evidence.
    conditions.extend([preferences.visibility("m", client), preferences.current(client)])
    params["app"] = client["app"]
    if topic_id is not None:
        conditions.append("m.topic_id=:topic_id")
        params["topic_id"] = topic_id
    elif topic is not None:
        conditions.append("m.topic_key=:topic")
        params["topic"] = topic
    return " AND ".join(conditions), params


def listed_values(params, prefix, values):
    names = []
    for index, value in enumerate(values):
        name = f"{prefix}{index}"
        params[name] = value
        names.append(":" + name)
    return ",".join(names)


def coverage_rows(db, client, day, topic, kinds, facts, topic_id=None):
    predicate, params = scope(client, day, topic, topic_id)
    targets = []
    if kinds:
        targets.append(f"m.kind IN ({listed_values(params, 'kind', kinds)})")
    if facts:
        targets.append(f"m.fact_key IN ({listed_values(params, 'fact', facts)})")
    return db.execute(f"""
        SELECT m.* FROM memories m WHERE {predicate} AND ({" OR ".join(targets)})
        ORDER BY m.occurred_on DESC, m.updated_at DESC, m.id
    """, params).fetchall()


def semantic_rows(db, client, day, topic, query, topic_id, search_field="text"):
    predicate, params = scope(client, day, topic, topic_id)
    exact = f"m.topic_id IN ({NAMED_TOPICS})"
    if search_field == "method":
        exact = "0"
        predicate += " AND m.method IS NOT NULL"
    return db.execute(f"""
        SELECT m.*, {exact} AS topic_match
        FROM memories m WHERE {predicate}
        ORDER BY m.occurred_on DESC, m.updated_at DESC, m.id
    """, {**params, "query": query.casefold()}).fetchall()


def keyword_candidates(db, client, day, topic, query, kinds, limit, topic_id=None, search_field="text"):
    predicate, params = scope(client, day, topic, topic_id)
    db.execute("CREATE TEMP TABLE search_tokens(term TEXT PRIMARY KEY)")
    prefix = METHOD_TERM_PREFIX if search_field == "method" else ""
    query_terms = terms(query)
    if prefix and query.strip() in context.GUIDE:
        # Only matching procedures may use up the candidate budget.
        tokens = ["pattern:" + query.strip()]
    else:
        tokens = method_terms(query) if prefix else query_terms
    db.executemany("INSERT INTO search_tokens VALUES (?)", ((term,) for term in tokens))
    params.update(query=query.casefold(), limit=limit, min_text=required_text_terms(query))
    if kinds:
        predicate += f" AND m.kind IN ({listed_values(params, 'need', (*kinds, 'unclassified'))})"
    partition = "PARTITION BY kind" if kinds else ""
    if search_field == "method":
        candidates = ""
        source = "hits h CROSS JOIN memories m ON m.id=h.memory_id"
        hit_join = ""
        predicate += " AND h.score>=:min_method_terms"
        params["min_method_terms"] = required_method_terms(query_terms)
        exact = "0"
    elif topic is None and topic_id is None:
        candidates = f"""
            named_topics AS ({NAMED_TOPICS}), candidates AS (
                SELECT memory_id, 0 AS exact FROM hits WHERE score>=:min_text
                UNION ALL
                SELECT m.id, 1 FROM named_topics n CROSS JOIN memories m
                WHERE m.user_id=:user AND m.topic_id=n.topic_id AND m.deleted=0
            ), selected AS (
                SELECT memory_id, MAX(exact) AS exact FROM candidates GROUP BY memory_id
            ),
        """
        source = "selected s CROSS JOIN memories m ON m.id=s.memory_id"
        hit_join = "LEFT JOIN hits h ON h.memory_id=m.id"
        exact = "s.exact"
    else:
        candidates = ""
        source = "memories m"
        hit_join = "LEFT JOIN hits h ON h.memory_id=m.id"
        exact = "1"
    return db.execute(f"""
        WITH hits AS (
            SELECT p.memory_id, SUM(p.weight) AS score
            FROM search_tokens q CROSS JOIN memory_terms p
            WHERE p.user_id=:user AND p.term=q.term
            GROUP BY p.memory_id
        ), {candidates} matched AS (
            SELECT m.id, m.kind, m.occurred_on, m.updated_at,
                   {exact} AS exact,
                   MIN(COALESCE(h.score, 0), 12) AS score
            FROM {source} {hit_join}
            WHERE {predicate}
        ), ranked AS (
            SELECT id, exact, ROW_NUMBER() OVER (
                {partition} ORDER BY exact DESC, score DESC, occurred_on DESC, updated_at DESC, id
            ) AS position FROM matched
        )
        SELECT m.*, ranked.exact AS topic_match FROM ranked JOIN memories m ON m.id=ranked.id
        WHERE position<=:limit
        ORDER BY m.occurred_on DESC, m.updated_at DESC, m.id
    """, params).fetchall()

def initialize_vectors(db):
    for table in VECTOR_TABLES.values():
        db.execute(f"""CREATE TABLE IF NOT EXISTS {table} (
            memory_id TEXT PRIMARY KEY, model TEXT NOT NULL, embedding BLOB NOT NULL
        )""")


def update_vector(db, item_id, data, model):
    for table in VECTOR_TABLES.values():
        db.execute(f"DELETE FROM {table} WHERE memory_id=?", (item_id,))
    if model is None or data["subject"] != "self":
        return
    for field, source in (("text", f'{data["topic"]}。{data["text"]}'), ("method", data["method"])):
        if source:
            db.execute(f"INSERT INTO {VECTOR_TABLES[field]} VALUES (?,?,?)",
                       (item_id, model.database_id, model.embed_passage(source)))


def backfill_vectors(db, model):
    while True:
        rows = db.execute("""
            SELECT m.id, m.topic, m.text, m.method, m.subject FROM memories m
            LEFT JOIN memory_vectors v ON v.memory_id=m.id AND v.model=?
            LEFT JOIN memory_method_vectors w ON w.memory_id=m.id AND w.model=?
            WHERE m.deleted=0 AND m.subject='self' AND m.superseded_by IS NULL
                AND (v.memory_id IS NULL OR (m.method IS NOT NULL AND w.memory_id IS NULL)) LIMIT 32
        """, (model.database_id, model.database_id)).fetchall()
        if not rows:
            return
        for row in rows:
            update_vector(db, row["id"], row, model)


def cosine_distance(left, right):
    from math import sqrt
    import struct

    a = [item[0] for item in struct.iter_unpack("<f", left)]
    b = [item[0] for item in struct.iter_unpack("<f", right)]
    divisor = sqrt(sum(x*x for x in a) * sum(y*y for y in b))
    if not divisor or len(a) != len(b):
        return 2.0
    return 1.0 - sum(x*y for x, y in zip(a, b)) / divisor


def native_distance(np):
    # Keep doubles for accumulation, including vectors close to the score cutoff.
    def cosine(left, right):
        if len(left)!=len(right) or not left or len(left)%4:
            return 2.0
        a = np.frombuffer(left, dtype="<f4").astype("float64")
        b = np.frombuffer(right, dtype="<f4").astype("float64")
        norm = (float(a @ a) * float(b @ b)) ** 0.5
        return 1.0 - float(a @ b) / norm if norm else 2.0
    return cosine


def vector_distance(db):
    try:
        import sqlite_vec
        db.enable_load_extension(True)
        try:
            sqlite_vec.load(db)
        finally:
            db.enable_load_extension(False)
    except (ImportError, AttributeError, OSError, sqlite3.Error):
        try:
            import numpy
            metric = native_distance(numpy)
        except ImportError:
            metric = cosine_distance
        db.create_function("vec_distance_cosine", 2, metric)


def vector_candidates(db, client, day, topic, query_vector, model_id, kinds, limit, cutoff, topic_id=None,
                      search_field="text"):
    predicate, params = scope(client, day, topic, topic_id)
    params.update(embedding=query_vector, model=model_id, limit=limit, max_distance=1-cutoff)
    if kinds:
        predicate += f" AND m.kind IN ({listed_values(params, 'need', (*kinds, 'unclassified'))})"
    partition = "PARTITION BY kind" if kinds else ""
    # Compare stored vectors and materialize original text only for qualifying top candidates.
    return db.execute(f"""
        WITH distances AS (
            SELECT m.id, m.kind, m.occurred_on, m.updated_at,
                   vec_distance_cosine(v.embedding, :embedding) AS distance
            FROM memories m JOIN {VECTOR_TABLES[search_field]} v ON v.memory_id=m.id
            WHERE {predicate} AND v.model=:model
        ), ranked AS (
            SELECT id, distance, ROW_NUMBER() OVER (
                {partition} ORDER BY distance, occurred_on DESC, updated_at DESC, id
            ) AS position FROM distances WHERE distance<=:max_distance
        )
        SELECT m.*, 1-ranked.distance AS similarity FROM ranked JOIN memories m ON m.id=ranked.id
        WHERE position<=:limit
        ORDER BY m.occurred_on DESC, m.updated_at DESC, m.id
    """, params).fetchall()
