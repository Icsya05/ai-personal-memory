"""Candidate local half of a versioned retention sidecar. No network calls.

A register survives a switch back to durable; absence is never an instruction
 to erase another device's choice. The encrypted transport and server rollout
 gate must be implemented before enabling this in a released client.
"""
import re
import hashlib
from uuid import uuid4
from .store import Problem

ID=re.compile(r"[0-9a-f]{32}")
MODES=("durable","task_only")

def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS memory_retention_register(
        id TEXT PRIMARY KEY, retention TEXT NOT NULL, change_id TEXT NOT NULL)""")
    seed_legacy(db)

def seed_legacy(db):
    # Earlier local candidates had only the derived task_only table.
    for row in db.execute("""SELECT memory_id FROM memory_task_only
        WHERE memory_id NOT IN (SELECT id FROM memory_retention_register)""").fetchall():
        ident=row[0]
        change=hashlib.sha256(("shiyi-retention-legacy/"+ident).encode()).hexdigest()[:32]
        db.execute("INSERT OR IGNORE INTO memory_retention_register VALUES (?,'task_only',?)",(ident,change))

def write_local(db,ident,mode):
    db.execute("""INSERT INTO memory_retention_register VALUES (?,?,?)
        ON CONFLICT(id) DO UPDATE SET retention=excluded.retention,change_id=excluded.change_id""",
        (ident,mode,uuid4().hex))

def read(db):
    stamp=db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]
    return dict(stamp=stamp,rows=[dict(r) for r in db.execute(
        "SELECT id,retention,change_id FROM memory_retention_register ORDER BY id")])

def validate(row):
    if (not isinstance(row,dict) or set(row)!={"id","retention","change_id"}
        or not isinstance(row["id"],str) or not ID.fullmatch(row["id"])
        or not isinstance(row["change_id"],str) or not ID.fullmatch(row["change_id"])
        or row["retention"] not in MODES):
        raise Problem(400,"记忆保留策略格式无效")
    return row

def commit(db,data):
    state=read(db)
    if state["stamp"]!=data.get("stamp"): return False
    if not isinstance(data.get("rows"),list): raise Problem(400,"保留策略格式无效")
    rows={}
    for row in data["rows"]:
        validate(row)
        if row["id"] in rows: raise Problem(400,"保留策略编号重复")
        rows[row["id"]]=row
    if not {r["id"] for r in state["rows"]} <= rows.keys():
        raise Problem(409,"不能省略已有保留策略")
    for ident,row in rows.items():
        existing=db.execute("SELECT user_id,subject,deleted FROM memories WHERE id=?",(ident,)).fetchone()
        if existing and existing["user_id"]!="local":
            raise Problem(409,"保留策略编号不属于当前账号")
        db.execute("""INSERT INTO memory_retention_register VALUES (:id,:retention,:change_id)
            ON CONFLICT(id) DO UPDATE SET retention=excluded.retention,change_id=excluded.change_id""",row)
        db.execute("DELETE FROM memory_task_only WHERE memory_id=?",(ident,))
        if row["retention"]=="task_only":
            from .preferences import restore_auto_archive
            restore_auto_archive(db,ident)
            db.execute("""INSERT INTO memory_task_only VALUES (?,NOT EXISTS(
                SELECT 1 FROM project_entries e JOIN projects p ON p.id=e.task_id AND p.user_id=e.user_id
                WHERE e.kind='link' AND e.ref_id=? AND p.status!='done' AND p.user_id='local'))""",(ident,ident))
    db.execute("UPDATE vault_revision SET n=n+1 WHERE id=1")
    from .backup import snapshot
    snapshot(db)
    return True
