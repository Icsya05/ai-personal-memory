"""Local long-running tasks. An explicit, per-connection run never changes ordinary recall."""
import base64
import io
import re
from datetime import date
from uuid import uuid4

from . import index
from .store import Problem, string, choice, day, now

TABLES = {
    "projects": "id,title,goal,status,version,updated_at",
    "project_entries": ("id,task_id,app,source_id,kind,title,body,source,approach,gap,stage,"
                        "occurred_on,ref_id,version,updated_at,knowledge,ability,method,family,review"),
}
STAGES = ("独立完成","提示后完成","仍有疑问","看过答案","过程记录")
KINDS = ("progress","attempt","material","link")
LIMIT = 1_500_000
ROUTING = """写任何记忆前先判断需不需要保存。优先排除不应保存的内容，再判断归属。
skip 表示不要写。用户拒绝记录、临时要求、别人的喜好、提问猜测都必须跳过，不能当偏好。
material 是有出处的外部资料、比赛规则、教材或经验帖，与本人能力分开。
attempt 是一次具体实践或解题，包括失败、卡住、看了解答。没做完且仍有困惑用「仍有疑问」，只看成品用「看过答案」，依靠提示做完用「提示后完成」，本人无提示做对用「独立完成」，其余用「过程记录」。
progress 是项目整体的里程碑、阶段计划、范围或目标变更。具体困难优先归入 attempt。
preference 仅限本人明确且跨场景稳定的喜好。必须使用普通 remember 工具，其他类别不得当偏好。"""
CLASSIFY = """先按消息的用途分流，再单独判断作答阶段。只看原文，不补充事实。
skip 跳过当前的提问、一次性指令、他人喜好和拒绝记录的内容。
material 带来源的规则、公告、教材内容、经验文章等，属于外部依据。
attempt 本人动手做的具体一件事、遇到的困难或参考解答的过程，不要求完成。
progress 整个项目的进度、范围或下一阶段安排，不写某道题具体怎么做。
preference 跨场景的本人长期喜好，使用普通 remember 保存。
示例：我在安装这一步反复失败 → attempt；安装工作收尾，接下来交付 → progress；设备说明要求先断电 → material；如何安装 → skip。"""
ASSESS = """只根据实际表现判断用户这次的阶段。先检查借助了什么。
看过答案：只阅读成品或看完整示范，没自己完成。
提示后完成：他人说出了关键步骤、给了思路才成功。
仍有疑问：尝试了但有困难，问题还没解决。
独立完成：没有帮助，亲自完成且正确。
过程记录：证据不足或只描述过程，不推测掌握。"""
OWNER = dict(user="local",app="owner",role="owner")


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS projects(
        id TEXT PRIMARY KEY,user_id TEXT NOT NULL DEFAULT 'local',title TEXT NOT NULL,
        goal TEXT NOT NULL,status TEXT NOT NULL,version INTEGER NOT NULL,updated_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS project_entries(
        id TEXT PRIMARY KEY,user_id TEXT NOT NULL DEFAULT 'local',task_id TEXT NOT NULL,
        app TEXT NOT NULL,source_id TEXT NOT NULL,kind TEXT NOT NULL,title TEXT NOT NULL,
        body TEXT NOT NULL,source TEXT NOT NULL,approach TEXT NOT NULL,gap TEXT NOT NULL,stage TEXT NOT NULL,
        occurred_on TEXT NOT NULL,ref_id TEXT,version INTEGER NOT NULL,updated_at TEXT NOT NULL,
        knowledge TEXT NOT NULL,ability TEXT NOT NULL,method TEXT NOT NULL,family TEXT NOT NULL,
        review TEXT NOT NULL, UNIQUE(task_id,app,source_id), UNIQUE(task_id,ref_id))""")
    columns={r["name"] for r in db.execute("PRAGMA table_info(project_entries)")}
    for name in ("knowledge","ability","method","family","review"):
        if name not in columns:
            default="normal" if name=="review" else ""
            db.execute(f"ALTER TABLE project_entries ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'")
    db.execute("""CREATE INDEX IF NOT EXISTS project_dates
                  ON project_entries(task_id,kind,occurred_on DESC,updated_at DESC)""")
    db.execute("""CREATE TABLE IF NOT EXISTS project_access(
        task_id TEXT NOT NULL,app TEXT NOT NULL, PRIMARY KEY(task_id,app))""")
    db.execute("""CREATE TABLE IF NOT EXISTS project_runs(
        id TEXT PRIMARY KEY,task_id TEXT NOT NULL,app TEXT NOT NULL,started TEXT NOT NULL)""")
    db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS project_search USING fts5(
        task,entry UNINDEXED,part UNINDEXED,heading,words,excerpt UNINDEXED)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS unlink_project AFTER UPDATE OF deleted,subject ON memories
        WHEN NEW.deleted=1 OR NEW.subject!='self' BEGIN
          DELETE FROM project_entries WHERE ref_id=NEW.id;
        END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS move_project_link AFTER UPDATE OF id ON memories
        WHEN OLD.id!=NEW.id BEGIN UPDATE project_entries SET ref_id=NEW.id WHERE ref_id=OLD.id; END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS revoke_project AFTER UPDATE OF active ON workspace_grants
        WHEN NEW.active=0 BEGIN
          DELETE FROM project_runs WHERE app=NEW.id;
          DELETE FROM project_access WHERE app=NEW.id;
        END""")


def fields(data):
    return dict(title=string(data,"title",100),goal=string(data,"goal",2000),
                status=choice(data,"status",("active","paused","done"),"active"))


def content(data):
    kind=choice(data,"kind",KINDS,None)
    if kind!="attempt" and any(data.get(k) for k in ("approach","gap","stage","knowledge","ability","method","family")):
        raise Problem(400,"做法、卡点和完成情况只适用于关键尝试")
    if kind!="material" and data.get("source"):
        raise Problem(400,"引用来源只适用于资料")
    if kind!="link" and data.get("ref_id"):
        raise Problem(400,"关联记忆请使用 link")
    if kind=="link" and (data.get("body") or data.get("title")):
        raise Problem(400,"关联只需原记忆编号，请勿复制正文")
    out=dict(kind=kind,occurred_on=day(data,"occurred_on"),ref_id=None,
             title="",body="",source="",stage="",gap="",approach="",knowledge="",ability="",method="",family="",review="normal")
    if kind=="link":
        out["ref_id"]=string(data,"ref_id",64)
        return out
    out["title"]=string(data,"title",180)
    raw=string(data,"body",LIMIT if kind=="material" else 8000)
    # Keep leading blank PDF pages so source page numbers stay correct.
    out["body"]=data["body"].strip(" \t\n\r") if kind=="material" else raw
    if kind=="material" and raw.count("\f")>=1000:
        raise Problem(413,"单份资料最多 1000 页，请分章导入")
    if kind=="material" and data.get("source"):
        out["source"]=string(data,"source",1000)
    if kind=="attempt":
        out["stage"]=choice(data,"stage",STAGES,"过程记录")
        out["review"]=choice(data,"review",("normal","keep","resolved","archive"),"normal")
        for key in ("approach","gap","knowledge","ability","method","family"):
            if data.get(key):
                out[key]=string(data,key,2000 if key in ("approach","gap") else 120)
    return out


def validate(data):
    ids=set()
    for row in data["projects"]:
        if not re.fullmatch("T[0-9A-F]{12}",row["id"]) or row["id"] in ids:
            raise ValueError()
        ids.add(row["id"])
        check_row(row,fields(row))
    entries=set()
    refs={m["id"] for m in data["memories"] if m["subject"]=="self" and not m["deleted"]}
    for row in data["project_entries"]:
        if row["task_id"] not in ids or row["id"] in entries or not re.fullmatch("[0-9a-f]{32}",row["id"]):
            raise ValueError()
        entries.add(row["id"])
        string(row,"app",200)
        string(row,"source_id",200)
        check_row(row,content(row))
        if row["ref_id"] and row["ref_id"] not in refs:
            raise ValueError()


def check_row(row,values):
    string(row,"updated_at",64)
    if (type(row["version"]) is not int or not 1<=row["version"]<2**62
            or any(row[k]!=v for k,v in values.items())):
        raise ValueError()


def tokens(text):
    return " ".join(sorted(index.terms(text)))


def project(db,row):
    if row["kind"]=="link":
        return
    heading=tokens(" ".join(row[k] for k in ("title","knowledge","ability","method","family")))
    for page,body in enumerate(row["body"].split("\f"),1):
        for start in range(0,len(body),700):
            chunk=body[start:start+800]
            words=tokens(" ".join([chunk,row["approach"],row["gap"]]))
            db.execute("INSERT INTO project_search VALUES (?,?,?,?,?,?)",
                       (row["task_id"],row["id"],f"{page}.{start//700+1}",heading,words,chunk))


def task(db,ident,client=OWNER):
    row=db.execute("SELECT * FROM projects WHERE id=?",(ident,)).fetchone()
    if row is None or (client["role"]!="owner" and not db.execute(
            "SELECT 1 FROM project_access WHERE task_id=? AND app=?",(ident,client["app"])).fetchone()):
        raise Problem(404,"任务不存在或未授权")
    result=dict(row)
    result.pop("user_id")
    if client["role"]=="owner":
        result["readers"]=[r[0] for r in db.execute("SELECT app FROM project_access WHERE task_id=?",(ident,))]
    return result


def listing(db,client=OWNER):
    return [dict(r) for r in db.execute("""SELECT p.id,title,goal,status,p.version,p.updated_at,
        (SELECT count(*) FROM project_entries e WHERE e.task_id=p.id) AS total
        FROM projects p WHERE ? OR EXISTS(
            SELECT 1 FROM project_access a WHERE a.task_id=p.id AND a.app=?)
        ORDER BY p.status='active' DESC,p.updated_at DESC""",(client["role"]=="owner",client["app"]))]


def open_task(lib,client,ident):
    with lib.connection(write=bool(ident)) as db:
        if not ident:
            return {"tasks":listing(db,client)}
        header=task(db,ident,client)
        run="R"+uuid4().hex
        db.execute("INSERT INTO project_runs VALUES (?,?,?,?)",(run,ident,client["app"],now()))
        db.execute("""DELETE FROM project_runs WHERE rowid IN (
            SELECT rowid FROM project_runs WHERE app=? ORDER BY rowid DESC LIMIT -1 OFFSET 500)""",
            (client["app"],))
        result=dict(run_id=run,**context(db,client,header,""))
    return supplement(lib,client,result,header["title"],"general")


def resolve(db,client,run):
    row=db.execute("SELECT task_id FROM project_runs WHERE id=? AND app=?",(run,client["app"])).fetchone()
    if not row:
        raise Problem(404,"此对话未连接任务，请重新调用 task_open")
    return task(db,row[0],client)


def focus(query):
    if not isinstance(query,str) or len(query)>500:
        raise Problem(400,"检索线索最多 500 字")
    raw=query.strip().rstrip("？?。")
    # Strip conversational wrappers only around a concrete noun phrase.
    match=re.fullmatch(r"(?:请|麻烦)?(?:你)?(?:给我|帮我|我想|想)?(?:复习|讲解|讲|学|练习|练|做|找|查)(?:一下|一讲|一学)?(?:一道|一个|几道)?([一-鿿a-zA-Z0-9]{2,18}?)(?:的)?(?:练习题|例题|题目|题|知识点)?",raw)
    return match[1] if match else query.strip()


def supplement(lib,client,result,query,purpose,method=None):
    """Keep task hits first, even when the ordinary library has many matches."""
    if purpose not in ("general","explain","plan"):
        raise Problem(400,"无效的查询用途")
    extra=result["supplement"]=[]
    seen={r["id"] for r in result["linked"]}
    if not query.strip():
        query=result["task"]["title"]
    request=dict(query=query,task=purpose,limit=10)
    if method:
        request["method"]=method
    keys=index.terms(query)
    def add(row,reason):
        if row["id"] not in seen:
            seen.add(row["id"])
            entry={k:row[k] for k in ("id","topic","text","occurred_on","stage","method","practice","kind") if k in row}
            entry["reason"]=reason
            extra.append(entry)
    # Prefer a dated original attempt over its derived skill summary for the same exercise.
    records=lib.recall(client,request)["evidence"]
    exercises={r["topic"].split("｜")[0] for r in records
               if r["kind"]=="exercise" and re.match(r"第\s*\d+\s*题",r["topic"])}
    for r in records:
        if r["kind"]=="skill" and r["topic"].split("｜")[0] in exercises:
            continue
        text=r["topic"]+" "+r["text"]
        match=len(keys & index.terms(text))
        if (r.get("patterns") or query.casefold() in text.casefold() or r["topic"].casefold() in query.casefold()
                or match>=max(2,min(4,(len(keys)+1)//2))
                or r["reason"] in ("同主题档案","明确标记的通用档案")):
            add(r,r["reason"])
        if len(extra)>=4:
            break
    if purpose=="explain":
        # Query only permitted preferences with explicit teaching cues, not every preference.
        cues="教学 讲题 学习诊断 讲解"
        with lib.connection() as db:
            db.execute("BEGIN")
            rows=index.keyword_candidates(db,client,date.today().isoformat(),None,cues,("preference",),15,None,"text")
            for r in rows:
                if r["kind"]=="preference" and re.search("教学|讲题|学习诊断|讲解",r["topic"]):
                    add(dict(r),"普通库中的教学偏好，需核对适用范围")
                if len(extra)>=6:
                    break
    return compact(result,query) if client["role"]!="owner" else result


def snippet(text,keys,limit):
    if len(text)<=limit:
        return text
    lower=text.casefold()
    start=min((lower.index(k) for k in keys if k in lower),default=0)
    start=min(len(text)-limit,max(0,start-limit//4))
    return ("…" if start else "")+text[start:start+limit]+("…" if start+limit<len(text) else "")


def compact(result,query):
    # Bound the combined context, including ordinary exercises imported as skills.
    keys=index.terms(query)
    def shorten(row):
        for field,size in (("text",230),("body",220),("excerpt",240),("approach",96),("gap",96),
                           ("source",100),("title",90),("topic",90),("method",90),("family",70),
                           ("knowledge",70),("ability",70),("goal",320)):
            if row.get(field):
                row[field]=snippet(row[field],keys,size)
        return {k:v for k,v in row.items() if v not in (None,"")}
    result["task"]=shorten(result["task"])
    if result["progress"]:
        result["progress"]=shorten(result["progress"])
    for group in ("attempts","materials","history"):
        result[group]=[shorten(r) for r in result[group]]
    def identity(title):
        match=re.match(r"第\s*(\d+)\s*题",title)
        return match[0] if match else title.casefold().strip()
    known={identity(r["title"]) for r in result["attempts"]}
    remaining=2-len(result["attempts"])
    cutoff=date.today()
    cutoff=cutoff.replace(year=cutoff.year-3,day=28 if (cutoff.month,cutoff.day)==(2,29) else cutoff.day)
    for group,limit in (("linked",2),("supplement",4)):
        selected=[]
        for r in result[group]:
            key=identity(r["topic"])
            if r["kind"]=="exercise" or re.match(r"第\s*\d+\s*题",key):
                if key in known or not remaining or r["occurred_on"]<cutoff.isoformat():
                    continue
                known.add(key)
                remaining-=1
            selected.append(shorten(r))
            if len(selected)==limit:
                break
        result[group]=selected
    return result


def recall(lib,client,run,query,purpose="general",method=None):
    query=focus(query)
    with lib.connection() as db:
        db.execute("BEGIN")
        result=dict(run_id=run,**context(db,client,resolve(db,client,run),query))
    return supplement(lib,client,result,query,purpose,method)

def read_material(lib,client,run,entry,part):
    """A hit is a citation pointer. The caller may read adjacent text without a dump."""
    if not isinstance(part,str) or not re.fullmatch(r"[1-9][0-9]{0,3}\.[1-9][0-9]{0,3}",part):
        raise Problem(400,"段落编号示例 2.1")
    page,section=map(int,part.split("."))
    with lib.connection() as db:
        db.execute("BEGIN")
        header=resolve(db,client,run)
        row=db.execute("""SELECT id,title,body,source,occurred_on,kind,approach,gap,stage FROM project_entries
            WHERE id=? AND task_id=? AND kind IN ('material','attempt','progress') AND occurred_on<=?""",
            (entry,header["id"],date.today().isoformat())).fetchone()
        if not row:
            raise Problem(404,"未找到该任务的资料")
        pages=row["body"].split("\f")
        start=(section-1)*700
        if page>len(pages) or start>=max(1,len(pages[page-1])):
            raise Problem(404,"该段落不存在")
        text=pages[page-1]
        nxt=f"{page}.{section+4}" if start+2800<len(text) else (f"{page+1}.1" if page<len(pages) else None)
        result=dict(id=row["id"],title=row["title"],kind=row["kind"],source=row["source"],
                    occurred_on=row["occurred_on"],part=part,excerpt=text[start:start+2800],
                    next_part=nxt,pages=len(pages))
        if row["kind"]=="attempt":
            result.update(stage=row["stage"],approach=row["approach"],gap=row["gap"])
        return result


def linked(db,client,ident,query=""):
    where,args=index.scope(client,date.today().isoformat(),None,None)
    args.update(task=ident)
    sql=f"""SELECT e.id AS link_id,e.version AS link_version,m.id,m.text,m.kind,m.topic,
             m.occurred_on,m.method FROM project_entries e JOIN memories m ON m.id=e.ref_id
             WHERE e.task_id=:task AND {where}"""
    if query:
        keys=sorted(index.terms(query))[:64]
        if not keys:
            return []
        params=index.listed_values(args,"q",keys)
        sql+=f""" AND m.id IN (SELECT memory_id FROM memory_terms WHERE user_id=:user AND term IN ({params})
                 GROUP BY memory_id HAVING count(*)>=:minimum)"""
        args["minimum"]=min(2,len(keys))
    sql+=" ORDER BY m.occurred_on DESC,m.updated_at DESC"
    if client["role"]!="owner":
        sql+=" LIMIT 6"
    return [dict(r) for r in db.execute(sql,args)]


# Recompute the current representative from evidence. No permanent deletion, counter or
# stale pointer to repair after an edit, an out-of-order import or a backup restore.
REPRESENTATIVES = """
WITH candidates AS (
    SELECT id,review,occurred_on,updated_at,stage,knowledge,ability,method,
        CASE WHEN family!='' THEN 'family:'||lower(trim(family))
             WHEN length(title)<5 AND knowledge='' AND ability='' AND method=''
                 THEN 'exact:'||title||':'||body
             ELSE 'title:'||lower(trim(title)) END AS identity_key,
        CASE WHEN review='keep' THEN ''
             WHEN review='resolved' THEN '已解决'
             WHEN review='archive' THEN '手动归档'
             WHEN occurred_on<date(:today,'-3 years') THEN '超过三年'
             ELSE '' END AS reason
    FROM project_entries WHERE task_id=:task AND kind='attempt' AND occurred_on<=:today
), ranked AS (
    SELECT id,reason,ROW_NUMBER() OVER(
        PARTITION BY identity_key,knowledge,ability,method,reason
        ORDER BY (review='keep') DESC,(stage NOT IN ('看过答案','过程记录')) DESC,
                 occurred_on DESC,updated_at DESC,id
    ) AS pos FROM candidates
), choices AS (
    SELECT id,CASE WHEN reason!='' THEN reason WHEN pos>1 THEN '同类已有代表题' ELSE '' END AS archive_reason
    FROM ranked
)
"""


def context(db,client,header,query):
    query=query.strip()
    ident=header["id"]
    today=date.today().isoformat()
    result=dict(task=header,progress=None,attempts=[],materials=[],history=[],
                linked=linked(db,client,ident,query))
    row=db.execute("""SELECT id,title,body,occurred_on FROM project_entries
        WHERE task_id=? AND kind='progress' AND occurred_on<=?
        ORDER BY occurred_on DESC,updated_at DESC LIMIT 1""",(ident,today)).fetchone()
    if row:
        result["progress"]=dict(row)
    if not query:
        result["attempts"]=[dict(r) for r in db.execute(REPRESENTATIVES+"""
            SELECT e.id,title,body,approach,gap,stage,occurred_on,knowledge,ability,method,family
            FROM project_entries e JOIN choices c ON e.id=c.id WHERE c.archive_reason=''
            ORDER BY occurred_on DESC,updated_at DESC LIMIT 1""",dict(task=ident,today=today))]
        result["materials"]=[dict(r) for r in db.execute("""SELECT id,title,source,occurred_on FROM project_entries
            WHERE task_id=? AND kind='material' AND occurred_on<=? ORDER BY updated_at DESC LIMIT 4""",(ident,today))]
        return result
    keys=sorted(index.terms(query))[:64]
    if not keys:
        return result
    # Only tokenizer output enters the FTS expression. Restrict by both index and source task.
    match='task:"'+ident+'" AND {heading words}:('+" OR ".join('"'+k+'"' for k in keys)+')'
    for kind,bucket in (("attempt","attempts"),("material","materials"),("progress","history")):
        seen=set()
        restrict=(REPRESENTATIVES if kind=="attempt" else "")
        included=" AND e.id IN (SELECT id FROM choices WHERE archive_reason='')" if restrict else ""
        for hit in db.execute(restrict+f"""SELECT e.id,e.title,e.source,e.approach,e.gap,e.stage,e.occurred_on,
                    e.knowledge,e.ability,e.method,e.family,
                    f.part,f.excerpt FROM project_search f JOIN project_entries e ON e.id=f.entry
                WHERE project_search MATCH :match AND e.task_id=:task AND e.kind=:kind AND e.occurred_on<=:today {included}
                ORDER BY bm25(project_search,0,0,0,4,1),e.occurred_on DESC,f.rowid LIMIT 80""",
                dict(match=match,task=ident,kind=kind,today=today)):
            text=" ".join(hit[k] for k in ("title","excerpt","approach","gap","knowledge","ability","method","family"))
            if query.casefold() not in text.casefold() and len(index.terms(text).intersection(keys))<min(2,len(keys)):
                continue
            if hit["id"] in seen:
                continue
            if kind=="progress" and result["progress"] and hit["id"]==result["progress"]["id"]:
                continue
            seen.add(hit["id"])
            result[bucket].append(dict(hit))
            if len(seen)>=(1 if kind=="progress" else 2):
                break
    return result


def inspect_task(lib,ident,query):
    query=focus(query)
    with lib.connection() as db:
        db.execute("BEGIN")
        result=context(db,OWNER,task(db,ident),query)
        if not query:
            result["entries"]=[dict(r) for r in db.execute(REPRESENTATIVES+"""
                SELECT e.id,kind,title,substr(body,1,220) AS preview,source,approach,gap,stage,
                occurred_on,version,app,knowledge,ability,method,family,review,c.archive_reason
                FROM project_entries e LEFT JOIN choices c ON e.id=c.id
                WHERE task_id=:task AND kind!='link' ORDER BY occurred_on DESC,updated_at DESC""",
                dict(task=ident,today=date.today().isoformat()))]
    return supplement(lib,OWNER,result,query,"general") if query else result


def writable(header,client):
    if client["role"] not in ("writer","owner"):
        raise Problem(403,"只读连接不能写入")
    if client["role"]!="owner" and header["status"]!="active":
        raise Problem(409,"任务已暂停或完成")


def save_entry(db,client,header,data,old=None):
    writable(header,client)
    values=content(data)
    ident=header["id"]
    if old and "link" in (old["kind"],values["kind"]):
        raise Problem(400,"请单独添加或解除关联")
    if values["kind"]=="link":
        where,args=index.scope(client,date.today().isoformat(),None,None)
        args["ref"]=values["ref_id"]
        if not db.execute(f"SELECT 1 FROM memories m WHERE m.id=:ref AND {where}",args).fetchone():
            raise Problem(404,"请选择仍有效且可访问的本人记忆")
        other=db.execute("SELECT id FROM project_entries WHERE task_id=? AND ref_id=?",
                         (ident,values["ref_id"])).fetchone()
        if other:
            return {"id":other[0],"created":False}
    if old:
        row={**dict(old),**values,"updated_at":now(),"version":old["version"]+1}
        db.execute("DELETE FROM project_search WHERE entry=?",(old["id"],))
        db.execute("DELETE FROM project_entries WHERE id=?",(old["id"],))
    else:
        source=uuid4().hex if client["role"]=="owner" else string(data,"source_id",200)
        prior=db.execute("SELECT * FROM project_entries WHERE task_id=? AND app=? AND source_id=?",
                         (ident,client["app"],source)).fetchone()
        if prior:
            if any(prior[k]!=v for k,v in values.items()):
                raise Problem(409,"该来源编号已有不同内容，请核对原记录")
            return dict(id=prior["id"],created=False)
        row=dict(values,id=uuid4().hex,task_id=ident,app=client["app"],source_id=source,version=1,updated_at=now())
    keys=TABLES["project_entries"]
    db.execute(f"INSERT INTO project_entries({keys}) VALUES ({','.join(':'+k for k in keys.split(','))})",row)
    project(db,row)
    return dict(id=row["id"],created=not old,version=row["version"])


def guard_write(text,kind):
    """Reject clear contradictions on automated writes only. Never silently reclassify."""
    if re.search(r"(?:请勿|别|不要|不用|禁止|不希望被)(?:把.{0,15}?)?(?:保存|记下|记录|记住|写入|存进|存入)",text):
        raise Problem(400,"原文包含不记录要求，请跳过，不要改写后重试")
    if kind in ("material","progress","preference") and re.match(
            r"^(?:你)?(?:能不能|可以|能否|能|可否)(?:帮我|告诉我|解释|讲解|教我).*[?？]$",text.strip()):
        raise Problem(400,"这是提问，不能作为已发生的进度、资料或偏好写入")
    if kind=="preference" and re.search(
        r"只限|仅限|就这次|仅这次|临时|[?？]$|"
        r"(?:他|她|同学|同事|朋友|家人|室友|同桌|客户|爸爸|妈妈|父亲|母亲|哥哥|弟弟|姐姐|妹妹|[表堂][兄弟姐妹])"
        r"(?:们)?(?:一直|比较|特别|平时|很|更|最|不|偏){0,3}(?:喜欢|中意|偏好|爱|青睐)",text.strip()):
        raise Problem(400,"原文含临时或他人偏好，不能作为本人长期偏好写入")


def record(lib,client,run,data):
    if data.get("kind")!="link":
        guard_write(data.get("body",""),data.get("kind"))
    if data.get("kind")=="attempt" and data.get("stage")=="独立完成":
        text=data.get("body","").strip()
        if re.search(r"^【(?:提示后完成|看过答案|仍有疑问)】|(?:提示|告诉|提醒|指出).{0,26}才(?:会|做|写|算|解|成功|完成)|"
                     r"(?:老师|同学|同桌|教练|师傅|助手).{0,8}(?:告诉|给|指出).{0,12}关键",text):
            raise Problem(400,"作答证据与独立完成冲突，请核对，不确定时只留过程记录")
    with lib.connection(write=True) as db:
        result=save_entry(db,client,resolve(db,client,run),data)
        from .backup import snapshot
        snapshot(db)  # Roll back if the expanded vault would exceed its backup limit.
        return result


def extract(data):
    try:
        raw=base64.b64decode(string(data,"file",16*1024*1024),validate=True)
        if raw.startswith(b"%PDF-"):
            from pypdf import PdfReader
            doc=PdfReader(io.BytesIO(raw))
            if doc.is_encrypted or len(doc.pages)>1000:
                raise Problem(400,"请提供未加密且不超过 1000 页的 PDF")
            parts=[]
            total=0
            for page in doc.pages:
                text=(page.extract_text() or "").replace("\f","\n").replace("\x00","")
                total+=len(text)+1
                if total>LIMIT:
                    raise Problem(413,"请按章节拆分，单份最多 150 万字")
                parts.append(text)
            body="\f".join(parts)
        else:
            body=raw.decode("utf-8-sig")
        if not body.strip() or "\x00" in body:
            raise ValueError()
        return {"body":body}
    except Problem:
        raise
    except Exception:
        raise Problem(400,"未能提取文字。请使用文字版 PDF 或 UTF-8 文本，扫描件请先识别文字。")


def check_version(row,data):
    if not row or row["version"]!=data.get("version"):
        raise Problem(409,"条目已变更，请刷新后再操作")


def dispatch(lib,verb,path,data):
    if (verb,path)==("POST","/projects/extract"):
        return extract(data)
    if (verb,path)==("POST","/projects/view"):
        return inspect_task(lib,string(data,"task_id",32),data.get("query",""))
    if (verb,path)==("POST","/projects/read"):
        verb,path="GET_ENTRY","/projects/entry"
    with lib.connection(write=verb!="GET_ENTRY") as db:
        if path=="/projects":
            result=manage(db,verb,data)
        elif path=="/projects/entry":
            ident=string(data,"task_id",32)
            header=task(db,ident)
            old=None
            if verb!="POST":
                old=db.execute("SELECT * FROM project_entries WHERE task_id=? AND id=?",
                               (ident,string(data,"id",64))).fetchone()
                if not old:
                    raise Problem(404,"未找到条目")
                if verb=="GET_ENTRY":
                    return dict(old)
                check_version(old,data)
            if verb=="DELETE":
                db.execute("DELETE FROM project_search WHERE entry=?",(old["id"],))
                db.execute("DELETE FROM project_entries WHERE id=?",(old["id"],))
                return {"removed":True}
            if verb not in ("POST","PATCH"):
                raise Problem(400,"操作无效")
            result=save_entry(db,OWNER,header,data,old)
        else:
            raise Problem(404,"无效操作")
        from .backup import snapshot
        snapshot(db)
        return result

def manage(db,verb,data):
    if verb not in ("POST","PATCH","DELETE"):
        raise Problem(400,"操作无效")
    if verb=="POST":
        ident="T"+uuid4().hex[:12].upper()
        version=1
    else:
        ident=string(data,"id",32)
        old=task(db,ident)
        check_version(old,data)
        version=old["version"]+1
    if verb=="DELETE":
        db.execute("DELETE FROM project_search WHERE task=?",(ident,))
        for table in ("project_entries","project_runs","project_access"):
            db.execute(f"DELETE FROM {table} WHERE task_id=?",(ident,))
        db.execute("DELETE FROM projects WHERE id=?",(ident,))
        return {"removed":True}
    readers=data.get("readers",[] if verb=="POST" else old["readers"])
    apps={r[0] for r in db.execute("SELECT id FROM workspace_grants WHERE active=1")}
    if not isinstance(readers,list) or any(not isinstance(a,str) or a not in apps for a in readers):
        raise Problem(400,"请选择有效的 AI 连接")
    row=dict(fields(data),id=ident,version=version,updated_at=now())
    db.execute("""INSERT INTO projects(id,title,goal,status,version,updated_at)
        VALUES (:id,:title,:goal,:status,:version,:updated_at)
        ON CONFLICT(id) DO UPDATE SET title=:title,goal=:goal,status=:status,
        version=:version,updated_at=:updated_at""",row)
    db.execute("DELETE FROM project_access WHERE task_id=?",(ident,))
    db.executemany("INSERT INTO project_access VALUES (?,?)",((ident,a) for a in set(readers)))
    db.execute("""DELETE FROM project_runs WHERE task_id=? AND app NOT IN
               (SELECT app FROM project_access WHERE task_id=?)""",(ident,ident))
    return task(db,ident)
