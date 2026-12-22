"""Identity and ordering of current preferences. Never infer identity from similarity."""
import re
import unicodedata


# Only a single, affirmative first-person statement or its direct negation.
# Structured clients should supply a stable, context-specific fact_key.
SIMPLE = re.compile(
    r"(?:我(?:现在|如今|已经|最近)?|(?:现在|如今|最近)我?)?"
    r"(?:不再|不太|很|非常|不)?喜欢"
    r"([\u3400-\u9fff0-9a-z ]{1,40}?)了?[。.!！]?"
)


def identity(record):
    if record["kind"] not in ("preference", "unclassified") or record["subject"] != "self":
        return None
    if record["fact_key"]:
        return "key:" + record["fact_key"] if record["kind"] == "preference" else None
    match = SIMPLE.fullmatch(unicodedata.normalize("NFKC", record["text"]).strip().lower())
    if match:
        target = " ".join(match[1].split())
        if target and not target.endswith(("吗", "呢", "吧", "么")):
            return "like:" + target
    return None


def initialize(db):
    if not any(c["name"] == "preference_key" for c in db.execute("PRAGMA table_info(memories)")):
        db.execute("ALTER TABLE memories ADD COLUMN preference_key TEXT")
        rows = db.execute("""SELECT * FROM memories WHERE deleted=0 AND subject='self'
                             AND kind IN ('preference','unclassified')""").fetchall()
        db.executemany("UPDATE memories SET preference_key=? WHERE id=?",
                       ((identity(row), row["id"]) for row in rows))
    db.execute("""CREATE INDEX IF NOT EXISTS preference_lookup
                  ON memories(user_id,topic_id,preference_key,occurred_on)
                  WHERE deleted=0 AND superseded_by IS NULL AND preference_key IS NOT NULL""")


def visibility(alias, client):
    if client["role"] == "owner" or client.get("scope") == "all_self":
        return "1"
    return f"""({alias}.app=:app OR EXISTS (
        SELECT 1 FROM memory_readers r WHERE r.memory_id={alias}.id AND r.app=:app))"""


def current(client):
    # Independent writers cannot edit each other's history. Compare only records the
    # caller can read, before matching keywords, ranking vectors or applying limits.
    # A profile slot has one current value per topic and dimension. Other fact
    # labels can describe multiple observations and must not be collapsed.
    return f"""((NOT (m.subject='self' AND m.kind IN ('goal','skill','background','constraint','time','decision')
          AND coalesce(m.fact_key,'') GLOB 'profile.*' AND EXISTS (
            SELECT 1 FROM memories p WHERE p.user_id=m.user_id AND p.topic_id=m.topic_id
              AND p.subject='self' AND p.kind=m.kind AND p.fact_key=m.fact_key
              AND p.deleted=0 AND p.superseded_by IS NULL
              AND p.occurred_on BETWEEN m.occurred_on AND :day
              AND (p.occurred_on>m.occurred_on OR p.rowid>m.rowid)
              AND (p.valid_until IS NULL OR p.valid_until>=:day)
              AND {visibility("p", client)}
          ))) AND (m.preference_key IS NULL OR (m.occurred_on<=:day AND NOT EXISTS (
        SELECT 1 FROM memories newer
        WHERE newer.user_id=m.user_id AND newer.topic_id=m.topic_id
          AND newer.preference_key=m.preference_key AND newer.preference_key IS NOT NULL
          AND newer.deleted=0 AND newer.superseded_by IS NULL
          AND newer.occurred_on BETWEEN m.occurred_on AND :day
          AND (newer.occurred_on>m.occurred_on OR newer.rowid>m.rowid)
          AND (newer.valid_until IS NULL OR newer.valid_until>=:day)
          AND {visibility("newer", client)}
    ))))"""


def archive(db, client, record):
    """Link durable revisions in one transaction. Late observations are history."""
    if not record["preference_key"] or record["valid_until"]:
        return
    rows = db.execute("""SELECT id,occurred_on FROM memories
        WHERE user_id=:user_id AND topic_id=:topic_id AND preference_key=:preference_key
          AND deleted=0 AND superseded_by IS NULL AND valid_until IS NULL
          AND (:owner OR app=:app) ORDER BY occurred_on DESC,rowid DESC""",
        dict(record,owner=client["role"]=="owner")).fetchall()
    if rows and rows[0]["occurred_on"] > record["occurred_on"]:
        record["superseded_by"] = rows[0]["id"]
        return
    db.executemany("""UPDATE memories SET superseded_by=?,updated_at=?,version=version+1
                      WHERE id=?""", ((record["id"], record["updated_at"], row["id"]) for row in rows))
