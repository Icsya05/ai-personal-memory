"""Per-user topic identifiers and explicitly approved names."""
from uuid import uuid4


def initialize(db, columns):
    if "topic_id" in columns:
        return
    db.execute("""CREATE TABLE memory_topics (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE memory_topic_names (
        user_id TEXT NOT NULL, name_key TEXT NOT NULL, name TEXT NOT NULL, topic_id TEXT NOT NULL,
        PRIMARY KEY (user_id, name_key)
    )""")
    db.execute("CREATE INDEX topic_names_by_id ON memory_topic_names(topic_id, name_key)")
    db.execute("ALTER TABLE memories ADD COLUMN topic_id TEXT")
    db.execute("CREATE INDEX memories_topic_id ON memories(user_id, topic_id, deleted)")
    for row in db.execute("""
        SELECT id,user_id,topic FROM memories WHERE deleted=0 ORDER BY occurred_on,updated_at,id
    """).fetchall():
        _, topic = ensure(db, row["user_id"], row["topic"])
        db.execute("UPDATE memories SET topic_id=? WHERE id=?", (topic["id"], row["id"]))


def by_name(db, user, name):
    return db.execute("""
        SELECT t.id, t.name FROM memory_topic_names n JOIN memory_topics t ON t.id=n.topic_id
        WHERE n.user_id=? AND n.name_key=?
    """, (user, name.casefold())).fetchone()


def by_id(db, user, topic_id):
    return db.execute("SELECT id,name FROM memory_topics WHERE user_id=? AND id=?",
                      (user, topic_id)).fetchone()


def ensure(db, user, name):
    known = by_name(db, user, name)
    if known:
        return False, dict(known)
    topic_id = uuid4().hex
    db.execute("INSERT INTO memory_topics VALUES (?,?,?)", (topic_id, user, name))
    add_name(db, user, topic_id, name)
    return True, {"id": topic_id, "name": name}


def add_name(db, user, topic_id, name):
    db.execute("INSERT INTO memory_topic_names VALUES (?,?,?,?)",
               (user, name.casefold(), name, topic_id))


def names(db, user):
    result = {}
    for row in db.execute("""
        SELECT t.id, t.name, n.name AS registered_name FROM memory_topics t
        JOIN memory_topic_names n ON n.topic_id=t.id
        WHERE t.user_id=? ORDER BY t.name,n.name
    """, (user,)):
        item = result.setdefault(row["id"], {"id": row["id"], "name": row["name"], "aliases": []})
        if row["registered_name"] != row["name"]:
            item["aliases"].append(row["registered_name"])
    return list(result.values())
