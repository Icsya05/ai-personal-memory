"""Local candidate: opt-in task-only visibility; never delete ordinary memory.
Not yet part of the cross-device wire format. Do not release independently.
"""
from .store import Problem, string

def initialize_store(db):
    db.execute("""CREATE TABLE IF NOT EXISTS memory_task_only(
        memory_id TEXT PRIMARY KEY, inactive INTEGER NOT NULL CHECK(inactive IN (0,1)))""")

def initialize_projects(db):
    refresh = """UPDATE memory_task_only SET inactive=NOT EXISTS(
        SELECT 1 FROM project_entries e JOIN projects p ON p.id=e.task_id
        AND p.user_id=e.user_id WHERE e.kind='link' AND e.ref_id=memory_task_only.memory_id
        AND p.status!='done' AND p.user_id='local')"""
    for name,event,table,condition in (
        ("link_insert","INSERT","project_entries","NEW.kind='link'"),
        ("link_delete","DELETE","project_entries","OLD.kind='link'"),
        ("link_update","UPDATE","project_entries","OLD.kind='link' OR NEW.kind='link'"),
        ("task_update","UPDATE OF status,user_id","projects","1"),
        ("task_delete","DELETE","projects","1"),
    ):
        db.execute(f"CREATE TRIGGER IF NOT EXISTS retention_{name} AFTER {event} ON {table} "
                   f"WHEN {condition} BEGIN {refresh}; END")
    db.execute("""CREATE TRIGGER IF NOT EXISTS retention_memory_arrives AFTER INSERT ON memories
        WHEN NEW.subject='self' AND NEW.deleted=0 AND EXISTS(SELECT 1 FROM memory_retention_register
            WHERE id=NEW.id AND retention='task_only')
        BEGIN INSERT OR REPLACE INTO memory_task_only VALUES (NEW.id,NOT EXISTS(
            SELECT 1 FROM project_entries e JOIN projects p ON p.id=e.task_id AND p.user_id=e.user_id
            WHERE e.kind='link' AND e.ref_id=NEW.id AND p.status!='done' AND p.user_id='local')); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS retention_memory_delete AFTER UPDATE OF deleted,subject ON memories
        WHEN NEW.deleted=1 OR NEW.subject!='self'
        BEGIN DELETE FROM memory_task_only WHERE memory_id=NEW.id; END""")

def set_policy(lib,data):
    if set(data)!={"memory_id","memory_version","retention"}:
        raise Problem(400,"请提供记忆编号、版本和保留方式")
    ident=string(data,"memory_id",32)
    policy=string(data,"retention",20)
    if policy not in ("durable","task_only") or type(data["memory_version"]) is not int:
        raise Problem(400,"保留方式或版本无效")
    with lib.connection(write=True) as db:
        row=db.execute("SELECT version FROM memories WHERE id=? AND user_id='local' AND deleted=0 AND subject='self'",(ident,)).fetchone()
        if not row or row["version"]!=data["memory_version"]:
            raise Problem(409,"记忆已变更，请重新核对")
        active=db.execute("""SELECT 1 FROM project_entries e JOIN projects p ON p.id=e.task_id
            AND p.user_id=e.user_id WHERE e.kind='link' AND e.ref_id=? AND e.user_id='local'
            AND p.status!='done' LIMIT 1""",(ident,)).fetchone()
        if policy=="task_only":
            if not active: raise Problem(409,"请先关联至少一个未结束的任务")
            from .preferences import restore_auto_archive
            restore_auto_archive(db,ident)
            db.execute("INSERT OR REPLACE INTO memory_task_only VALUES (?,0)",(ident,))
        else:
            db.execute("DELETE FROM memory_task_only WHERE memory_id=?",(ident,))
        from .retention_exchange import write_local
        write_local(db,ident,policy)
        db.execute("UPDATE vault_revision SET n=n+1 WHERE id=1")
        from .backup import snapshot
        snapshot(db)
        return {"memory_id":ident,"retention":policy}

def create_linked(lib,data):
    from . import projects
    import re
    if set(data)!={"task_id","task_version","memory"} or not isinstance(data["memory"],dict):
        raise Problem(400,"请提供任务和记忆")
    memory=dict(data["memory"])
    if memory.get("subject")!="self" or not re.fullmatch(r"[0-9a-f]{32}",str(memory.get("source_id",""))):
        raise Problem(400,"仅可关联本人记忆，请使用有效来源编号")
    with lib.connection(write=True) as db:
        header=projects.task(db,string(data,"task_id",32))
        projects.check_version(header,{"version":data["task_version"]})
        created,row=lib.create(memory,projects.OWNER,transaction=db)
        edge=projects.save_entry(db,projects.OWNER,header,dict(kind="link",
            occurred_on=row["occurred_on"],ref_id=row["id"],ref_version=row["version"]))
        from .backup import snapshot
        snapshot(db)
        return dict(memory_id=row["id"],link_id=edge["id"],created=created)
