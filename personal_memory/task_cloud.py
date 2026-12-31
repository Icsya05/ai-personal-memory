"""Separate owner transports for tasks and associations. Link rows contain opaque IDs only, never ordinary content or grants."""
import json
import re
from . import projects,practice,backup
from .store import Problem,string


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS task_cloud_state(
        id INTEGER PRIMARY KEY CHECK(id=1),rev INTEGER NOT NULL,base TEXT NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS task_unlinks(id TEXT PRIMARY KEY)")
    db.execute("INSERT OR IGNORE INTO task_cloud_state VALUES (1,0,'{}')")

    db.execute("""CREATE TABLE IF NOT EXISTS association_cloud_state(
        id INTEGER PRIMARY KEY CHECK(id=1),rev INTEGER NOT NULL,base TEXT NOT NULL,
        pending TEXT NOT NULL,restoring INTEGER NOT NULL DEFAULT 0)""")
    db.execute("INSERT OR IGNORE INTO association_cloud_state VALUES (1,0,'{}','[]',0)")
    db.execute("CREATE TABLE IF NOT EXISTS retired_tasks(id TEXT PRIMARY KEY)")
    # Also retire generations on ordinary deletion, subject exclusion or task removal.
    db.execute("""CREATE TRIGGER IF NOT EXISTS retire_link AFTER DELETE ON project_entries
        WHEN OLD.kind='link' AND (SELECT restoring FROM association_cloud_state)=0
        BEGIN INSERT OR IGNORE INTO task_unlinks VALUES(OLD.id); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS retire_task AFTER DELETE ON projects
        WHEN OLD.user_id='local' AND (SELECT restoring FROM association_cloud_state)=0
        BEGIN INSERT OR IGNORE INTO retired_tasks VALUES(OLD.id); END""")


def remember_unlink(db, edge):
    # A previous upload may have succeeded just before its local CAS failed.
    # Keep explicit removals even when that edge was never in our acknowledged base.
    db.execute("INSERT OR IGNORE INTO task_unlinks(id) VALUES (?)", (edge,))


def read(db):
    stamp=db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]
    rev,base=db.execute("SELECT rev,base FROM task_cloud_state WHERE id=1").fetchone()
    headers=[dict(r) for r in db.execute("""SELECT id,title,goal,status,updated_at,label_rules,target_on
                                          FROM projects WHERE user_id='local'""")]
    entries=[dict(r) for r in db.execute("""SELECT id,task_id,kind,title,body,source,approach,gap,stage,
            occurred_on,updated_at,knowledge,ability,method,family,review,next_step,milestone_state,due_on,edition,valid_until FROM project_entries
            WHERE user_id='local' AND kind!='link'""")]
    return dict(stamp=stamp,rev=rev,base=json.loads(base),rows=headers+entries)


def read_links(db):
    stamp=db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]
    rev,base,pending=db.execute("SELECT rev,base,pending FROM association_cloud_state").fetchone()
    links=[dict(r) for r in db.execute("""SELECT 'L'||id AS id,task_id,kind,ref_id,occurred_on,updated_at
        FROM project_entries WHERE user_id='local' AND kind='link'""")]
    removed=[dict(id="L"+r[0],deleted=True) for r in db.execute("SELECT id FROM task_unlinks")]
    return dict(stamp=stamp,rev=rev,base=json.loads(base),rows=links+json.loads(pending)+removed,
                deletedTasks=[r[0] for r in db.execute("SELECT id FROM retired_tasks")])


def parse(rows):
    headers,entries={},{}
    if not isinstance(rows,list):
        raise Problem(400,"长任务格式无效")
    for r in rows:
        if not isinstance(r,dict):
            raise Problem(400,"长任务格式无效")
        key=string(r,"id",33)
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
        if not old and db.execute("SELECT 1 FROM projects WHERE id=?",(key,)).fetchone():
            raise Problem(409,"任务编号冲突")
        if old and all(old[k]==v for k,v in row.items()):
            continue
        db.execute("""INSERT INTO projects(id,title,goal,status,version,updated_at,label_rules,target_on)
            VALUES (:id,:title,:goal,:status,1,:updated_at,:label_rules,:target_on)
            ON CONFLICT(id) DO UPDATE SET title=:title,goal=:goal,status=:status,label_rules=:label_rules,
            updated_at=:updated_at,target_on=:target_on,version=version+1""",row)
        if old and old["label_rules"]!=row["label_rules"]:
            practice.rebuild(db,key)
    old_entries={r["id"]:dict(r) for r in db.execute("SELECT * FROM project_entries WHERE user_id='local' AND kind!='link'")}
    for key in old_entries.keys()-entries.keys():
        db.execute("DELETE FROM project_search WHERE entry=?",(key,))
        db.execute("DELETE FROM project_entries WHERE id=?",(key,))
    columns=projects.TABLES["project_entries"]
    for key,row in entries.items():
        old=old_entries.get(key)
        if old and (old["task_id"]!=row["task_id"] or old["ref_id"]!=row["ref_id"]):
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
    for task in data.get("deletedTasks",[]):
        if not re.fullmatch("T[0-9A-F]{12}",task) or task in headers:
            raise Problem(400,"无效任务墓碑")
        db.execute("INSERT OR IGNORE INTO retired_tasks VALUES(?)",(task,))
    pending=json.loads(db.execute("SELECT pending FROM association_cloud_state").fetchone()[0])
    if pending:
        _install(db,pending)
    backup.snapshot(db)
    db.execute("UPDATE task_cloud_state SET rev=?,base=? WHERE id=1",(rev,json.dumps(base)))
    return {"ok":True,"stamp":db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]}


def _install(db, rows):
    pending=[]
    retired={r[0] for r in db.execute("SELECT id FROM retired_tasks")}
    for r in rows:
        key=r["id"][1:]
        if r["task_id"] in retired or db.execute(
                "SELECT 1 FROM memories WHERE id=? AND (user_id!='local' OR deleted=1 OR subject!='self')",
                (r["ref_id"],)).fetchone():
            remember_unlink(db,key)
            continue
        if not db.execute("SELECT 1 FROM projects WHERE id=? AND user_id='local'",(r["task_id"],)).fetchone():
            pending.append(r)
            continue
        row=dict(projects.content(r),id=key,updated_at=r["updated_at"],task_id=r["task_id"],
                 app="cloud",source_id=key,version=1)
        columns=projects.TABLES["project_entries"]
        db.execute(f"INSERT INTO project_entries({columns}) VALUES ({','.join(':'+k for k in columns.split(','))})",row)
    db.execute("UPDATE association_cloud_state SET pending=?",(json.dumps(pending),))


def commit_links(db,data):
    state=read_links(db)
    if (state["stamp"]!=data.get("stamp") or state["rev"]!=data.get("expected")
            or state["stamp"]!=data.get("ordinaryStamp",state["stamp"])):
        return {"ok":False}
    rev,base,rows=data.get("rev"),data.get("base"),data.get("rows")
    if type(rev) is not int or rev<state["rev"] or not isinstance(base,dict) or not isinstance(rows,list):
        raise Problem(409,"关联状态已变更")
    old={r["id"]:r for r in state["rows"]}
    seen,pairs,new=set(),set(),[]
    for r in rows:
        if not isinstance(r,dict):
            raise Problem(400,"关联记录格式无效")
        edge=string(r,"id",33)
        if not re.fullmatch("L[0-9a-f]{32}",edge) or edge in seen:
            raise Problem(400,"关联编号无效")
        seen.add(edge)
        if r=={"id":edge,"deleted":True}:
            remember_unlink(db,edge[1:])
            db.execute("DELETE FROM project_entries WHERE kind='link' AND id=? AND user_id='local'",(edge[1:],))
            continue
        pair=(string(r,"task_id",13),string(r,"ref_id",32))
        if (pair in pairs or not re.fullmatch("T[0-9A-F]{12}",pair[0]) or not re.fullmatch("[0-9a-f]{32}",pair[1])
                or set(r)!={"id","kind","task_id","ref_id","occurred_on","updated_at"} or r["kind"]!="link"):
            raise Problem(400,"关联记录格式无效")
        string(r,"updated_at",64)
        projects.content(r)
        pairs.add(pair)
        if edge in old and old[edge]!=r:
            raise Problem(409,"不能更改已有关系")
        if not db.execute("SELECT 1 FROM project_entries WHERE kind='link' AND id=? AND user_id='local'",(edge[1:],)).fetchone():
            new.append(r)
    if old.keys()-seen:
        raise Problem(409,"不能省略已有关系或墓碑")
    _install(db,new)
    db.execute("UPDATE association_cloud_state SET rev=?,base=?",(rev,json.dumps(base)))
    db.execute("UPDATE vault_revision SET n=n+1 WHERE id=1")
    backup.snapshot(db)
    return {"ok":True,"stamp":db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]}
