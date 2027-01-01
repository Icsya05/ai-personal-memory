"""Owner-only transport. Never export grants, documents, external sources or API secrets."""
import json
import re

from . import backup, index, topics, task_cloud, retention_exchange
from .store import Problem, now


def read(db):
    stamp = db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]
    pending = {r[0] for r in db.execute("SELECT id FROM restore_pending")}
    records = []
    inactive={r[0] for r in db.execute("SELECT memory_id FROM memory_task_only WHERE inactive=1")}
    for row in db.execute("""SELECT id,deleted,subject,topic,text,method,kind,fact_key,occurred_on,
                            valid_until,superseded_by FROM memories WHERE user_id='local' ORDER BY rowid"""):
        if row["deleted"] or row["subject"] != "self":
            # Local exclusion marker. The client only serializes it for previously synced IDs.
            records.append(dict(id=row["id"], deleted=True))
        else:
            item = dict(row)
            item["superseded"] = bool(item.pop("superseded_by"))
            if item["id"] in inactive: item["task_inactive"]=True
            records.append(item)
        if row["id"] in pending:
            records[-1]["restoring"] = True
    return dict(stamp=stamp, records=records)


def commit_changes(lib, db, changes):
    # Move local provenance, original documents and derived indexes together.
    for change in changes:
        old = change.get("recoveredFrom")
        if not old:
            continue
        new = change["id"]
        moved = db.execute("""UPDATE memories SET id=? WHERE id=? AND subject='self'
                              AND deleted=0 AND id IN (SELECT id FROM restore_pending)""", (new,old))
        if moved.rowcount != 1:
            raise Problem(409, "恢复状态已变更")
        for table in ("notion_documents","memory_terms","memory_readers","memory_vectors","memory_method_vectors"):
            db.execute(f"UPDATE {table} SET memory_id=? WHERE memory_id=?", (new,old))
        db.execute("UPDATE memories SET superseded_by=? WHERE superseded_by=?", (new,old))
        # A recovered copy is not the old task link. Preserve a temporary
        # policy on the new ID, initially inactive until explicitly linked.
        policy=db.execute("SELECT retention FROM memory_retention_register WHERE id=?",(old,)).fetchone()
        if policy and policy[0]=="task_only":
            from .retention_exchange import write_local
            write_local(db,new,"task_only")
            db.execute("DELETE FROM memory_task_only WHERE memory_id=?",(old,))
            db.execute("INSERT OR REPLACE INTO memory_task_only VALUES (?,1)",(new,))
    for change in changes:
        apply(lib, db, change)
    db.execute("DELETE FROM restore_pending")


def apply(lib, db, m):
    key = m["id"]
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise Problem(400, "同步记录编号无效")
    old = db.execute("SELECT * FROM memories WHERE id=?", (key,)).fetchone()
    if old and old["user_id"] != "local":
        raise Problem(409, "同步编号冲突")
    if m.get("deleted") is True:
        if not old:
            db.execute("""INSERT INTO memories(id,user_id,app,source_id,readers,deleted,updated_at)
                          VALUES (?,'local','cloud','deleted:'||?,'[]',1,?)""",(key,key,now()))
        if old and not old["deleted"] and old["subject"] == "self":
            db.execute("""UPDATE memories SET deleted=1,text=NULL,method=NULL,topic=NULL,subject=NULL,
                kind=NULL,fact_key=NULL,preference_key=NULL,topic_key=NULL,topic_id=NULL,readers='[]',
                fingerprint=NULL,occurred_on=NULL,valid_until=NULL,superseded_by=NULL,
                updated_at=?,version=version+1 WHERE id=?""", (now(),key))
            index.clear_projection(db,key)
            index.update_vector(db,key,old,None)
        return
    if old and old["deleted"] and db.execute("SELECT 1 FROM restore_pending WHERE id=?", (key,)).fetchone():
        db.execute("DELETE FROM memories WHERE id=?", (key,))
        old = None
    if old and (old["deleted"] or old["subject"] != "self"):
        raise Problem(409, "本机已删除或移出本人范围的记录不能被覆盖")
    data = {k:m[k] for k in ("text","topic","kind","occurred_on")}
    for field in ("method","fact_key","valid_until"):
        data[field] = m.get(field) or None
    row = lib.clean(dict(data, subject="self"), "local")
    topic = topics.ensure(db, "local", row["topic"])[1]
    row.update(id=key, topic=topic["name"], topic_id=topic["id"], updated=now(),
               readers=old["readers"] if old else "[]",
               archived=(old and old["superseded_by"] or key) if m.get("superseded") else None)
    db.execute("""INSERT INTO memories(id,user_id,app,source_id,readers,subject,topic,topic_id,text,
        method,kind,fact_key,occurred_on,valid_until,preference_key,superseded_by,updated_at)
        VALUES (:id,'local','cloud',:id,:readers,'self',:topic,:topic_id,:text,:method,:kind,
        :fact_key,:occurred_on,:valid_until,:preference_key,:archived,:updated)
        ON CONFLICT(id) DO UPDATE SET topic=:topic,topic_id=:topic_id,text=:text,method=:method,
        kind=:kind,fact_key=:fact_key,occurred_on=:occurred_on,valid_until=:valid_until,
        preference_key=:preference_key,superseded_by=:archived,updated_at=:updated,version=version+1""",row)
    index.project(db,key,"local",row,replace=True)
    index.update_vector(db,key,row,None)


def session(lib):
    path = lib.vault.home / "cloud.bin"
    return json.loads(backup.protect(path.read_bytes(), True)) if path.exists() else {}


def dispatch(lib, verb, path, body):
    with lib.cloud_lock:
        if verb == "GET" and path == "/cloud/session":
            return session(lib)
        if verb == "POST" and path == "/cloud/session":
            # Different desktop processes have separate cloud_lock objects. Serialize
            # the binding/generation check and atomic session replacement together.
            with lib.vault.guard():
                old = session(lib)
                if not body.get("binding") or old.get("binding",body["binding"]) != body["binding"]:
                    raise Problem(409, "本机记忆库已绑定其他账号")
                if old.get("generation") != body.get("previous"):
                    raise Problem(409, "账号状态已变更，请刷新页面")
                backup.write_file(lib.vault.home / "cloud.bin", backup.protect(backup.dump(body)))
            return {"ok":True}
        if (verb,path) in (("GET","/cloud/retention"),("POST","/cloud/retentioncommit")):
            active=session(lib)
            if not active.get("key") or (verb=="POST" and (
                    not active.get("taskEnabled") or active.get("generation")!=body.get("generation"))):
                raise Problem(409,"请先登录并开启长任务同步")
            with lib.connection(write=verb=="POST") as db:
                if verb=="GET":
                    db.execute("BEGIN")
                    state=retention_exchange.read(db)
                    state["inactive"]=[r[0] for r in db.execute(
                        "SELECT memory_id FROM memory_task_only WHERE inactive=1 ORDER BY memory_id")]
                    return state
                return {"ok":retention_exchange.commit(db,body)}
        if (verb,path) in (("GET","/cloud/tasks"),("POST","/cloud/taskcommit"),
                           ("GET","/cloud/tasklinks"),("POST","/cloud/tasklinkcommit")):
            active=session(lib)
            if not active.get("key") or not active.get("taskEnabled") or (
                    verb=="POST" and active.get("generation")!=body.get("generation")):
                raise Problem(409,"长任务同步未开启或账号状态已变更")
            with lib.connection(write=verb=="POST") as db:
                if verb=="GET":
                    db.execute("BEGIN")
                    return task_cloud.read_links(db) if path.endswith("tasklinks") else task_cloud.read(db)
                if path.endswith("tasklinkcommit"):
                    return task_cloud.commit_links(db,body)
                return task_cloud.commit(db,body)
        if (verb,path) in (("GET","/cloud/references"),("GET","/cloud/referencestamp"),("POST","/cloud/referencecommit")):
            from . import reference_archive
            active=session(lib)
            if not active.get("key") or not active.get("referenceEnabled") or (
                verb=="POST" and active.get("generation")!=body.get("generation")):
                raise Problem(409,"Reference sync disabled or account changed")
            with lib.connection(write=verb=="POST") as db:
                if verb=="GET":
                    db.execute("BEGIN")
                    state=reference_archive.read(db)
                    return {"stamp":state["stamp"]} if path.endswith("stamp") else state
                return reference_archive.commit(db,body)
        if verb == "GET" and path == "/cloud/stamp":
            with lib.connection() as db:
                return {"stamp":db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]}
        if verb == "GET" and path == "/cloud/read":
            with lib.connection() as db:
                db.execute("BEGIN")
                return read(db)
        if verb == "POST" and path == "/cloud/commit":
            active = session(lib)
            if not active.get("key") or active.get("generation") != body.get("generation"):
                raise Problem(409, "账号状态已变更")
            with lib.connection(write=True) as db:
                if db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0] != body["stamp"]:
                    return {"ok":False}
                commit_changes(lib, db, body["changes"])
            return {"ok":True}
    raise Problem(404, "接口不存在")
