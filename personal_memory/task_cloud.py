"""Task-only owner transport. Never transmit local grants, runs, source IDs or links."""
import json
import re
from . import projects,practice,backup
from .store import Problem,string


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS task_cloud_state(
        id INTEGER PRIMARY KEY CHECK(id=1),rev INTEGER NOT NULL,base TEXT NOT NULL)""")
    db.execute("INSERT OR IGNORE INTO task_cloud_state VALUES (1,0,'{}')")


def read(db):
    stamp=db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]
    rev,base=db.execute("SELECT rev,base FROM task_cloud_state WHERE id=1").fetchone()
    headers=[dict(r) for r in db.execute("""SELECT id,title,goal,status,updated_at,label_rules,target_on
                                          FROM projects WHERE user_id='local'""")]
    entries=[dict(r) for r in db.execute("""SELECT id,task_id,kind,title,body,source,approach,gap,stage,
            occurred_on,updated_at,knowledge,ability,method,family,review,next_step,milestone_state,due_on,edition,valid_until FROM project_entries
            WHERE user_id='local' AND kind!='link'""")]
    return dict(stamp=stamp,rev=rev,base=json.loads(base),rows=headers+entries)


def parse(rows):
    headers,entries={},{}
    if not isinstance(rows,list):
        raise Problem(400,"长任务格式无效")
    for r in rows:
        if not isinstance(r,dict):
            raise Problem(400,"长任务格式无效")
        key=string(r,"id",32)
        stamp=string(r,"updated_at",64)
        if re.fullmatch("T[0-9A-F]{12}",key) and key not in headers:
            headers[key]=dict(projects.fields(r),id=key,updated_at=stamp)
        elif re.fullmatch("[0-9a-f]{32}",key) and key not in entries and r.get("kind") in ("attempt","progress","material","milestone"):
            entries[key]=dict(projects.content(r),id=key,updated_at=stamp,task_id=string(r,"task_id",13))
        else:
            raise Problem(400,"长任务编号或类型无效")
    if any(e["task_id"] not in headers for e in entries.values()):
        raise Problem(400,"任务条目缺少所属任务")
    return headers,entries


def commit(db,data):
    stamp=db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]
    if stamp!=data.get("stamp"):
        return {"ok":False}
    rev,base=data.get("rev"),data.get("base")
    if (type(rev) is not int or rev<db.execute("SELECT rev FROM task_cloud_state").fetchone()[0]
            or not isinstance(base,dict)):
        raise Problem(409,"长任务云端状态已变更")
    headers,entries=parse(data.get("rows"))
    previous={r["id"]:dict(r) for r in db.execute("SELECT * FROM projects WHERE user_id='local'")}
    for key in previous.keys()-headers.keys():
        projects.manage(db,"DELETE",previous[key])
    for key,row in headers.items():
        old=previous.get(key)
        if old and all(old[k]==v for k,v in row.items()):
            continue
        db.execute("""INSERT INTO projects(id,title,goal,status,version,updated_at,label_rules,target_on)
            VALUES (:id,:title,:goal,:status,1,:updated_at,:label_rules,:target_on)
            ON CONFLICT(id) DO UPDATE SET title=:title,goal=:goal,status=:status,label_rules=:label_rules,
            updated_at=:updated_at,target_on=:target_on,version=version+1""",row)
        if old and old["label_rules"]!=row["label_rules"]:
            practice.rebuild(db,key)
    old_entries={r["id"]:dict(r) for r in db.execute("SELECT * FROM project_entries WHERE kind!='link' AND user_id='local'")}
    for key in old_entries.keys()-entries.keys():
        db.execute("DELETE FROM project_search WHERE entry=?",(key,))
        db.execute("DELETE FROM project_entries WHERE id=?",(key,))
    columns=projects.TABLES["project_entries"]
    for key,row in entries.items():
        old=old_entries.get(key)
        if old and old["task_id"]!=row["task_id"]:
            raise Problem(409,"不能跨任务移动同一条记录")
        if old and all(old[k]==v for k,v in row.items()):
            continue
        if old:
            db.execute("DELETE FROM project_search WHERE entry=?",(key,))
            db.execute("DELETE FROM project_entries WHERE id=?",(key,))
        row.update(app=old["app"] if old else "cloud",source_id=old["source_id"] if old else key,
                   version=old["version"]+1 if old else 1)
        db.execute(f"INSERT INTO project_entries({columns}) VALUES ({','.join(':'+k for k in columns.split(','))})",row)
        projects.project(db,row)
    backup.snapshot(db)
    db.execute("UPDATE task_cloud_state SET rev=?,base=? WHERE id=1",(rev,json.dumps(base)))
    return {"ok":True,"stamp":db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]}
