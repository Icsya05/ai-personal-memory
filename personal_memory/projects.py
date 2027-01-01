"""Local long-running tasks. An explicit, per-connection run never changes ordinary recall."""
import base64
import io
import json
import re
from hashlib import sha256
from itertools import zip_longest
from datetime import date
from uuid import uuid4

from . import index, local_materials, practice, task_labels, teaching, prerequisites as foundations
from .store import Problem, string, choice, day, now

EXTRA_FIELDS = ("milestone_state","due_on","edition","valid_until")
TABLES = {
    "projects": "id,title,goal,status,version,updated_at,label_rules,target_on",
    "project_entries": ("id,task_id,app,source_id,kind,title,body,source,approach,gap,stage,"
                        "occurred_on,ref_id,version,updated_at,knowledge,ability,method,family,review,next_step,"+",".join(EXTRA_FIELDS)),
}
STAGES = ("独立完成","提示后完成","仍有疑问","看过答案","过程记录")
KINDS = ("progress","attempt","material","milestone","link")
LIMIT = 1_500_000
ROUTING = """写任何记忆前先判断需不需要保存。优先排除不应保存的内容，再判断归属。
skip 表示不要写。用户拒绝记录、临时要求、别人的喜好、提问猜测都必须跳过，不能当偏好。
material 是有出处的外部资料、比赛规则、教材或经验帖，与本人能力分开。
attempt 是一次具体实践或解题，包括失败、卡住、看了解答。没做完且仍有困惑用「仍有疑问」，只看成品用「看过答案」，依靠提示做完用「提示后完成」，本人无提示做对用「独立完成」，其余用「过程记录」。
progress 是项目整体的里程碑、阶段计划、范围或目标变更。具体困难优先归入 attempt。
preference 仅限本人明确且跨场景稳定的喜好。必须使用普通 remember 工具，其他类别不得当偏好。"""
CLASSIFY = """先按消息的用途分流，再单独判断作答阶段。只看原文，不补充事实。
新记录优先使用普通记忆；明确属于当前任务时通过 run_id 关联。attempt、progress 为旧版兼容分类，不为同一经历重复写任务正文。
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
    for name in ("knowledge","ability","method","family","review","next_step")+EXTRA_FIELDS:
        if name not in columns:
            default="normal" if name=="review" else ""
            db.execute(f"ALTER TABLE project_entries ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'")
    if not any(r["name"]=="label_rules" for r in db.execute("PRAGMA table_info(projects)")):
        db.execute("ALTER TABLE projects ADD COLUMN label_rules TEXT NOT NULL DEFAULT ''")
    if not any(r["name"]=="target_on" for r in db.execute("PRAGMA table_info(projects)")):
        db.execute("ALTER TABLE projects ADD COLUMN target_on TEXT NOT NULL DEFAULT ''")
    practice.initialize(db)
    local_materials.initialize(db)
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
    db.execute("""CREATE TRIGGER IF NOT EXISTS unlink_pending_project AFTER INSERT ON memories
        WHEN NEW.deleted=1 OR NEW.subject!='self' BEGIN
          DELETE FROM project_entries WHERE ref_id=NEW.id;
        END""")
    # Recovery copies are different memories. Do not retarget a historical
    # association to a new ID after a cloud deletion.
    db.execute("DROP TRIGGER IF EXISTS move_project_link")
    db.execute("""CREATE TRIGGER IF NOT EXISTS revoke_project AFTER UPDATE OF active ON workspace_grants
        WHEN NEW.active=0 BEGIN
          DELETE FROM project_runs WHERE app=NEW.id;
          DELETE FROM project_access WHERE app=NEW.id;
        END""")


def fields(data):
    labels=data.get("label_rules","")
    task_labels.rules(labels)
    return dict(title=string(data,"title",100),goal=string(data,"goal",2000),label_rules=labels.strip(),
                target_on=day(data,"target_on") if data.get("target_on") else "",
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
    out.update(dict.fromkeys(EXTRA_FIELDS,""))
    if kind=="milestone":
        out["milestone_state"]=choice(data,"milestone_state",("planned","active","done"),"planned")
        if data.get("due_on"):
            out["due_on"]=day(data,"due_on")
    elif data.get("milestone_state") or data.get("due_on"):
        raise Problem(400,"阶段状态和计划完成日期仅用于里程碑")
    if kind=="material":
        if data.get("edition"):
            out["edition"]=string(data,"edition",80)
        if data.get("valid_until"):
            out["valid_until"]=day(data,"valid_until")
    elif data.get("edition") or data.get("valid_until"):
        raise Problem(400,"资料版本和有效期仅用于资料")
    out["next_step"]=""
    if data.get("next_step"):
        if kind!="progress":
            raise Problem(400,"下次起点仅用于进度记录")
        out["next_step"]=string(data,"next_step",320)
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
    if kind=="material" and out["body"]==local_materials.MARKER:
        local_materials.validate_manifest(out)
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
    memory_ids={m["id"] for m in data["memories"]}
    refs={m["id"] for m in data["memories"] if m["subject"]=="self" and not m["deleted"]}
    for row in data["project_entries"]:
        if row["task_id"] not in ids or row["id"] in entries or not re.fullmatch("[0-9a-f]{32}",row["id"]):
            raise ValueError()
        entries.add(row["id"])
        string(row,"app",200)
        string(row,"source_id",200)
        check_row(row,content(row))
        if row["ref_id"] and row["ref_id"] not in refs:
            # A task snapshot can arrive before the ordinary one. The edge
            # remains invisible until a matching current self record exists.
            if (not re.fullmatch("[0-9a-f]{32}",row["ref_id"])
                    or row["ref_id"] in memory_ids):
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
    if row["kind"]=="attempt":
        practice.project(db,row)
    heading=tokens(" ".join(row[k] for k in ("title","knowledge","ability","method","family","next_step","edition")))
    for page,body in enumerate(row["body"].split("\f"),1):
        for start in range(0,len(body),700):
            chunk=body[start:start+800]
            words=tokens(" ".join([chunk,row["approach"],row["gap"]]))
            db.execute("INSERT INTO project_search VALUES (?,?,?,?,?,?)",
                       (row["task_id"],row["id"],f"{page}.{start//700+1}",heading,words,chunk))


def task(db,ident,client=OWNER):
    row=db.execute("SELECT * FROM projects WHERE id=? AND user_id=?",(ident,client["user"])).fetchone()
    if row is None or (client["role"]!="owner" and not db.execute(
            """SELECT 1 FROM workspace_grants g WHERE g.id=? AND g.active=1 AND
                (g.task_access=1 OR EXISTS(SELECT 1 FROM project_access a WHERE a.task_id=? AND a.app=g.id))""",
            (client["app"],ident)).fetchone()):
        raise Problem(404,"任务不存在或未授权")
    result=dict(row)
    result.pop("user_id")
    if client["role"]!="owner":
        result.pop("label_rules")
    else:
        result["readers"]=[r[0] for r in db.execute("SELECT app FROM project_access WHERE task_id=?",(ident,))]
    return result


# Completion is a claim with evidence, not a prediction from elapsed time.
MILESTONE_EVIDENCE = "\n\n【完成依据】\n"
MILESTONE_AI_EVIDENCE = "\n\n完成或状态变更依据："

def completion_evidence(body):
    if isinstance(body,str):body=stage_parts(body)[1]
    if not isinstance(body,str) or body.startswith("【AI 建议】\n"):
        return False
    parts=re.split(r"\n\n(?:【完成依据】\n|完成或状态变更依据：)",body)
    return len(parts)>1 and bool(parts[0].strip() and parts[-1].strip())

MILESTONE_SUGGESTION = "【AI 建议】\n"

# Readable v1-compatible envelope: older clients retain the relationship in
# body instead of silently dropping an unknown wire field.
STAGE_PREFIX = re.compile(r"^【所属阶段：([0-9a-f]{32})】\n")

def stage_parts(body):
    match=STAGE_PREFIX.match(body or "")
    return (match.group(1),body[match.end():]) if match else (None,body or "")

def stage_children(db,ident,parent):
    marker="【所属阶段："+parent+"】\n"
    return db.execute("""SELECT id,version,title,milestone_state,due_on,occurred_on,body
        FROM project_entries WHERE task_id=? AND kind='milestone'
        AND substr(body,1,?)=? ORDER BY due_on='',due_on,occurred_on,id""",
        (ident,len(marker),marker)).fetchall()

def stage_stats(rows):
    confirmed=sum(r["milestone_state"]=="done" and completion_evidence(r["body"]) for r in rows)
    unverified=sum(r["milestone_state"]=="done" for r in rows)-confirmed
    return dict(total=len(rows),confirmed=confirmed,unverified=unverified,
                percent=(confirmed*100+len(rows)//2)//len(rows) if rows else None)

def prepare_stage(db,header,data,old):
    data=dict(data)
    prior=stage_parts(old["body"])[0] if old and old["kind"]=="milestone" else None
    if not isinstance(data.get("body",""),str):raise Problem(400,"阶段正文无效")
    incoming,body=stage_parts(data.get("body",""))
    parent=data.get("parent_id",incoming or prior) or None
    if parent is not None and (not isinstance(parent,str) or not re.fullmatch("[a-f0-9]{32}",parent)):
        raise Problem(400,"无效的所属阶段")
    if incoming and incoming!=parent:
        raise Problem(409,"所属阶段不一致")
    if parent:
        row=db.execute("SELECT * FROM project_entries WHERE task_id=? AND id=? AND kind='milestone'",
                       (header["id"],parent)).fetchone()
        if not row or stage_parts(row["body"])[0] or (old and old["id"]==parent):
            raise Problem(400,"小进度只能属于同一任务的一级阶段")
        if old and stage_children(db,header["id"],old["id"]):
            raise Problem(409,"已有小进度的阶段不能移入其他阶段")
        if row["milestone_state"]=="done" and completion_evidence(row["body"]) and data.get("milestone_state")!="done":
            raise Problem(409,"请先重新打开已完成的大阶段")
    if old and old["kind"]=="milestone" and not prior:
        children=stage_children(db,header["id"],old["id"])
        if data.get("milestone_state")=="done" and any(
            r["milestone_state"]!="done" or not completion_evidence(r["body"]) for r in children):
            raise Problem(409,"请先完成并核实所有小进度")
    data["body"]=("【所属阶段："+parent+"】\n" if parent else "")+body
    return data

MILESTONE_ACTUAL = """task_id=? AND kind='milestone' AND occurred_on<=?
    AND substr(body,1,?)<>?"""


def milestone_progress(db,ident):
    args=(ident,date.today().isoformat(),len(MILESTONE_SUGGESTION),MILESTONE_SUGGESTION)
    rows=db.execute(f"SELECT id,milestone_state,body FROM project_entries WHERE {MILESTONE_ACTUAL}",args).fetchall()
    children={}
    for row in rows:
        parent,_=stage_parts(row["body"])
        if parent:children.setdefault(parent,[]).append(row)
    roots=[r for r in rows if not stage_parts(r["body"])[0]]
    stats=stage_stats(roots)
    for r in roots:
        if r["milestone_state"]=="done" and completion_evidence(r["body"]) and any(
            c["milestone_state"]!="done" or not completion_evidence(c["body"]) for c in children.get(r["id"],[])):
            stats["confirmed"]-=1;stats["unverified"]+=1
    if stats["total"]:stats["percent"]=(stats["confirmed"]*100+stats["total"]//2)//stats["total"]
    return stats


def owner_stage_children(lib,ident,parent,offset):
    if type(offset) is not int or not 0<=offset<=100000 or not re.fullmatch("[a-f0-9]{32}",parent):
        raise Problem(400,"阶段或页码无效")
    with lib.connection() as db:
        db.execute("BEGIN")
        task(db,ident)
        root=db.execute("SELECT body FROM project_entries WHERE task_id=? AND id=? AND kind='milestone'",
                        (ident,parent)).fetchone()
        if not root or stage_parts(root["body"])[0]:
            raise Problem(404,"未找到一级阶段")
        rows=[r for r in stage_children(db,ident,parent) if r["occurred_on"]<=date.today().isoformat()
              and not stage_parts(r["body"])[1].startswith(MILESTONE_SUGGESTION)]
        result=[]
        for r in rows[offset:offset+10]:
            item=dict(r); body=item.pop("body")
            item["confirmed"]=item["milestone_state"]=="done" and completion_evidence(body)
            result.append(item)
        return dict(progress=stage_stats(rows),milestones=result,page_size=10,
                    next_offset=offset+10 if len(rows)>offset+10 else None)


def owner_milestone_page(lib,ident,offset):
    if type(offset) is not int or not 0<=offset<=100000:
        raise Problem(400,"里程碑页码无效")
    size=4
    with lib.connection() as db:
        db.execute("BEGIN")
        task(db,ident)
        stats=milestone_progress(db,ident)
        args=(ident,date.today().isoformat(),len(MILESTONE_SUGGESTION),MILESTONE_SUGGESTION,size+1,offset)
        rows=db.execute(f"""SELECT id,version,title,milestone_state,due_on,occurred_on,body
            FROM project_entries WHERE {MILESTONE_ACTUAL}
            AND substr(body,1,6)<>'【所属阶段：'
            ORDER BY due_on='',due_on,occurred_on,id LIMIT ? OFFSET ?""",args).fetchall()
        result=[]
        for row in rows[:size]:
            entry=dict(row); body=entry.pop("body")
            children=[r for r in stage_children(db,ident,entry["id"])
                if r["occurred_on"]<=date.today().isoformat() and not stage_parts(r["body"])[1].startswith(MILESTONE_SUGGESTION)]
            entry["children_progress"]=stage_stats(children)
            entry["confirmed"]=(entry["milestone_state"]=="done" and completion_evidence(body)
                and all(r["milestone_state"]=="done" and completion_evidence(r["body"]) for r in children))
            result.append(entry)
    return dict(progress=stats,milestones=result,page_size=size,next_offset=offset+size if len(rows)>size else None)



def listing(db,client=OWNER):
    rows = [dict(r) for r in db.execute("""SELECT p.id,title,goal,status,target_on,p.version,p.updated_at,
        (SELECT count(*) FROM project_entries e WHERE e.task_id=p.id) AS total
        FROM projects p WHERE ? OR EXISTS(
            SELECT 1 FROM workspace_grants g WHERE g.id=? AND g.active=1 AND
            (g.task_access=1 OR EXISTS(SELECT 1 FROM project_access a WHERE a.task_id=p.id AND a.app=g.id)))
        ORDER BY p.status='active' DESC,p.updated_at DESC""",(client["role"]=="owner",client["app"]))]
    if client["role"]=="owner":
        for row in rows:row["milestone_progress"]=milestone_progress(db,row["id"])
    return rows


def resume_focus(db,header,entry,version,part,today):
    row=db.execute("""SELECT id,version,title,kind,source,edition,valid_until,occurred_on,review,
                    knowledge,method,body,ability,stage,gap,updated_at
                    FROM project_entries WHERE id=? AND task_id=? AND kind IN ('material','attempt')
                    AND occurred_on<=? AND (valid_until='' OR valid_until>=?)""",(entry,header["id"],today.isoformat(),today.isoformat())).fetchone()
    if not row or (row["kind"]=="attempt" and practice.excluded(row,today)):
        raise Problem(404,"接续条目不可用，请重新选择任务内的题目或资料")
    if version is not None and (type(version) is not int or row["version"]!=version):
        raise Problem(409,"接续条目已修改，请从最新记录重新连接")
    # Resolve by primary key, not a scan of the unindexed FTS entry column.
    pages=row["body"].split("\f")
    if part is None:
        part=next((f"{i}.1" for i,p in enumerate(pages,1) if p.strip()),"1.1")
    page,start=page_offset(part)
    if page>len(pages) or start>=len(pages[page-1]):
        raise Problem(404,"接续段落不存在，请重新选择")
    return row,part,pages[page-1][start:start+800]


def resume_at(db,client,header,entry,version,part):
    """A copied reference carries no authority. Resolve it against the current task and entry."""
    today=date.today()
    row,part,excerpt=resume_focus(db,header,entry,version,part,today)
    cue=row["knowledge"] or row["title"]
    result=context(db,client,header,cue)
    if row["kind"]=="attempt" and row["method"] and row["method"]!=cue:
        # The method can locate a relevant source without becoming part of the attempt summary.
        matches=passages(db,header["id"],today.isoformat(),row["method"],"material")
        known={r["id"] for r in matches}
        result["materials"]=(matches+[r for r in result["materials"] if r["id"] not in known])[:2]
    result["focus"]=dict(id=entry,kind=row["kind"],version=row["version"],part=part)
    if row["kind"]=="material":
        item={k:row[k] for k in ("id","title","source","occurred_on","edition","valid_until")}
        result["materials"]=[dict(item,part=part,excerpt=excerpt)]
    else:
        result["attempts"]=[{k:row[k] for k in ("id","title","occurred_on","ability","stage","gap")}]
    return result,cue


HANDOFF_LIMIT = 1200
HANDOFF_CHANGED = "任务或记录已变化，请重新打开预览。"


def handoff_clip(text,limit):
    """Count UTF-16 units like the workspace textarea, without splitting a surrogate pair."""
    encoded=text.encode("utf-16-le")
    if len(encoded)<=2*limit:
        return text
    return encoded[:2*(limit-1)].decode("utf-16-le","ignore").rstrip()+"…"


def handoff_preview(lib,data,today):
    request_task=string(data,"task_id",32)
    task_version=data.get("task_version")
    entry=data.get("entry_id")
    version=data.get("entry_version")
    part=data.get("part")
    include_page=data.get("include_page",False)
    stamp=data.get("stamp")
    if (type(task_version) is not int or type(include_page) is not bool
            or (stamp is not None and (not isinstance(stamp,str) or not re.fullmatch("[a-f0-9]{64}",stamp)))
            or (entry is None and (version is not None or part is not None or include_page))
            or (entry is not None and (not isinstance(entry,str) or type(version) is not int))):
        raise Problem(400,"预览定位无效，请重新打开预览。")
    with lib.connection() as db:
        db.execute("BEGIN")
        try:
            header=task(db,request_task)
            if header["version"]!=task_version:
                raise Problem(409,HANDOFF_CHANGED)
            focus=resume_focus(db,header,entry,version,part,today) if entry is not None else None
        except Problem as exc:
            raise Problem(409,HANDOFF_CHANGED) from exc
        progress=db.execute("""SELECT id,version,occurred_on,next_step,updated_at FROM project_entries
            WHERE task_id=? AND kind='progress' AND occurred_on<=?
            ORDER BY occurred_on DESC,updated_at DESC,id LIMIT 1""",(request_task,today.isoformat())).fetchone()

    # Recheck the content as well as versions: a remote snapshot can replace a same-version row.
    header["readers"].sort()
    row,part,excerpt=focus if focus else (None,None,None)
    state=(header,dict(progress) if progress else None,dict(row) if focus else None,part)
    current=sha256(json.dumps(state,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    if stamp is not None and stamp!=current:
        raise Problem(409,HANDOFF_CHANGED)

    reference=dict(task_id=request_task)
    if focus:
        reference.update(entry_id=entry,entry_version=version,part=part)
    pointer=json.dumps(reference,ensure_ascii=False,separators=(",",":"))
    locator="\n".join((
        "请在本次对话调用拾忆 task_open，参数为 "+pointer+"。",
        "后续仅在本对话使用返回的 run_id。接续条目失效时请告诉我，别换成其他记录。",
        "遇到具体问题先用 task_recall 查任务证据，讲解用 purpose=explain。我卡住或主动要旧例时，再传 stuck=true。",
        "注明出处。只有我提供明确证据才用 task_add 更新任务；不要把你的解答算成我的独立成果或写入个人画像。",
    ))
    lines=[
        locator,
        "任务："+handoff_clip(header["title"],80),
        "目标："+handoff_clip(header["goal"],160),
    ]
    if progress and progress["next_step"]:
        lines.append("起点（"+progress["occurred_on"]+"）："+handoff_clip(progress["next_step"],105))
    page_available=False
    if focus:
        lines.append(("题目：" if row["kind"]=="attempt" else "资料：")
                     +handoff_clip(row["title"],90)+" · "+row["occurred_on"])
        if row["kind"]=="attempt":
            condition=task_labels.normalized(row["ability"])
            lines.append("当时作答："+row["stage"]+(" · "+condition if foundations.mode(condition) else ""))
            if row["gap"]:
                lines.append("当时卡点："+handoff_clip(row["gap"],130))
            lines.append("请根据我的新作答判断当前情况。")
        else:
            page=part.split(".",1)[0]
            lines.append("定位：第 "+page+" 页 · 段 "+part.split(".",1)[1])
            page_available=True
            if include_page:
                lines.append("第 "+page+" 页节选 · 出处："+handoff_clip(row["source"] or "未记录",85)+"\n"
                             +handoff_clip(excerpt,260))
    if include_page and not page_available:
        raise Problem(400,"仅可附上选定资料的当前页节选。")
    return dict(text=handoff_clip("\n".join(lines),HANDOFF_LIMIT),locator=locator,
                stamp=current,page_available=page_available)


def open_task(lib,client,ident,entry_id=None,entry_version=None,part=None,offset=0):
    if type(offset) is not int or not 0<=offset<=2**31-1 or (ident and offset):
        raise Problem(400,"仅列出任务时可指定有效的起始位置")
    if (entry_id is not None and not ident) or (entry_id is None and (entry_version is not None or part is not None)):
        raise Problem(400,"从具体条目接续时需要任务编号和条目编号")
    with lib.connection(write=bool(ident)) as db:
        if not ident:
            return teaching.task_list(db,client,offset) if client["role"]!="owner" else {"tasks":listing(db,client)}
        header=task(db,ident,client)
        if entry_id is None:
            result,cue=context(db,client,header,""),header["title"]
        else:
            result,cue=resume_at(db,client,header,entry_id,entry_version,part)
        run="R"+uuid4().hex
        db.execute("INSERT INTO project_runs VALUES (?,?,?,?)",(run,ident,client["app"],now()))
        db.execute("""DELETE FROM project_runs WHERE rowid IN (
            SELECT rowid FROM project_runs WHERE app=? ORDER BY rowid DESC LIMIT -1 OFFSET 500)""",
            (client["app"],))
        result["run_id"]=run
    return supplement(lib,client,result,cue,"general",opening=True)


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


def supplement(lib,client,result,query,purpose,method=None,opening=False,stuck=False):
    """Keep task hits first, even when the ordinary library has many matches."""
    if purpose not in ("general","explain","plan"):
        raise Problem(400,"无效的查询用途")
    extra=result["supplement"]=[]
    seen={r["id"] for r in result["linked"]}
    if not query.strip():
        query=result["task"]["title"]
    request=dict(query=query,task=purpose,limit=10)
    if purpose=="explain" and not stuck:
        method=None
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
        matched_method=method and r.get("method") and (r["reason"]=="做法关键词命中" or r.get("patterns"))
        if (matched_method or r.get("patterns") or query.casefold() in text.casefold() or r["topic"].casefold() in query.casefold()
                or match>=max(2,min(4,(len(keys)+1)//2))
                or r["reason"] in ("同主题档案","明确标记的通用档案")):
            add(r,r["reason"])
        if len(extra)>=(10 if purpose=="explain" else 4):
            break
    if purpose=="explain":
        # Query only permitted preferences with explicit teaching cues, not every preference.
        cues="教学 讲题 学习诊断 讲解"
        with lib.connection() as db:
            db.execute("BEGIN")
            rows=index.keyword_candidates(db,client,date.today().isoformat(),None,cues,("preference",),24,None,"text")
            for r in rows:
                if r["kind"]=="preference" and teaching.preference_applies(r["topic"],query,result["task"]):
                    add(dict(r),"普通库中的教学偏好，需核对适用范围")
            if not any(r["kind"]=="background" for r in extra+result["linked"]):
                stage=teaching.global_stage(db,client)
                if stage:
                    add(stage,"通用阶段，仅供参考")
    if client["role"]!="owner" and (opening or purpose=="explain"):
        return teaching.packet(result,query,stuck=stuck,opening=opening)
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
                term=row.get("matched_term",query).casefold()
                words={term} if field=="excerpt" and term and term in row[field].casefold() else keys
                row[field]=snippet(row[field],words,size)
        return {k:v for k,v in row.items() if v not in (None,"")}
    result["task"]=shorten(result["task"])
    if result["progress"]:
        result["progress"]=shorten(result["progress"])
    for group in ("attempts","materials","history","milestones"):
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


def recall(lib,client,run,query,purpose="general",method=None,facets=None,stuck=False,prerequisites=None):
    if prerequisites is not None and purpose!="explain":
        raise Problem(400,"前置知识仅用于讲解检索")
    if type(stuck) is not bool:
        raise Problem(400,"卡住状态需为布尔值")
    query=focus(query)
    if facets and not query:
        query=next(iter(practice.filters(facets).values()))
    with lib.connection() as db:
        db.execute("BEGIN")
        header=resolve(db,client,run)
        result=dict(run_id=run,**context(db,client,header,query,facets,explain=purpose=="explain"))
        if purpose=="explain" and client["role"]!="owner":
            target=practice.filters(facets).get("knowledge") or query
            foundations.collect(db,client,header["id"],target,prerequisites,date.today(),result)
            known={r["id"] for r in result["linked"]}
            result["linked"].extend(r for r in teaching.linked_basics(db,client,header["id"]) if r["id"] not in known)
    return supplement(lib,client,result,query,purpose,method,stuck=stuck)

def suggestions(lib,client,run,field,hint="",knowledge=""):
    with lib.connection() as db:
        db.execute("BEGIN")
        task_id=resolve(db,client,run)["id"]
        today=date.today()
        labels=practice.suggestions(db,task_id,today,field,hint,knowledge)
        result=dict(field=field,labels=labels)
        if field=="method":
            result["guidance"]=task_labels.METHOD_GUIDE
            examples=practice.method_examples(db,task_id,today,labels,knowledge)
            if examples:
                result["examples"]=examples
        return result


def page_offset(part):
    if not isinstance(part,str) or not re.fullmatch(r"[1-9][0-9]{0,3}\.[1-9][0-9]{0,3}",part):
        raise Problem(400,"段落编号示例 2.1")
    page,section=map(int,part.split("."))
    return page,(section-1)*700


def read_material(lib,client,run,entry,part,entry_version=None):
    """A hit is a citation pointer. The caller may read adjacent text without a dump."""
    page,start=page_offset(part)
    section=start//700+1
    with lib.connection() as db:
        db.execute("BEGIN")
        header=resolve(db,client,run)
        today=date.today()
        row=db.execute("""SELECT id,version,title,body,source,occurred_on,kind,approach,gap,stage,method,
            review,edition,valid_until,milestone_state,due_on FROM project_entries
            WHERE id=? AND task_id=? AND kind IN ('material','attempt','progress','milestone') AND occurred_on<=?
            AND (valid_until='' OR valid_until>=?)""",
            (entry,header["id"],today.isoformat(),today.isoformat())).fetchone()
        if not row:
            raise Problem(404,"未找到该任务的资料")
        if entry_version is not None:
            if type(entry_version) is not int or row["version"]!=entry_version:
                raise Problem(409,"接续条目已修改，请从最新记录重新连接")
            if row["kind"]=="attempt" and practice.excluded(row,today):
                raise Problem(404,"接续条目不可用，请重新选择任务内的题目")
        if row["kind"]!="material" or row["body"]!=local_materials.MARKER:
            pages=row["body"].split("\f")
            if page>len(pages) or start>=max(1,len(pages[page-1])):
                raise Problem(404,"该段落不存在")
            text=pages[page-1]
            nxt=f"{page}.{section+4}" if start+2800<len(text) else (f"{page+1}.1" if page<len(pages) else None)
            result=dict(id=row["id"],title=row["title"],kind=row["kind"],source=row["source"],
                        occurred_on=row["occurred_on"],part=part,excerpt=text[start:start+2800],
                        next_part=nxt,pages=len(pages))
            result.update({k:row[k] for k in EXTRA_FIELDS if row[k]})
            if row["kind"]=="attempt":
                result.update(stage=row["stage"],approach=row["approach"],gap=row["gap"])
                if row["method"]:
                    result["method"]=row["method"]
            return result
    return local_materials.read(lib,client,run,entry,entry_version,part)


def backlinks(db):
    """Owner UI only. Resolve both ends in the same SQLite snapshot."""
    where,args=index.scope(OWNER,date.today().isoformat(),None,None,include_task_history=True)
    rows=db.execute(f"""SELECT e.task_id,m.id FROM project_entries e
        JOIN projects p ON p.id=e.task_id AND p.user_id=e.user_id
        JOIN memories m ON m.id=e.ref_id AND m.user_id=e.user_id
        WHERE e.kind='link' AND {where} ORDER BY p.updated_at DESC""",args)
    result={}
    for task_id,memory_id in rows:
        result.setdefault(memory_id,[]).append(task_id)
    return result


def linked(db,client,ident,query=""):
    where,args=index.scope(client,date.today().isoformat(),None,None,include_task_history=not query)
    args.update(task=ident)
    sql=f"""SELECT e.id AS link_id,e.version AS link_version,m.id,m.text,m.kind,m.topic,
             m.occurred_on,m.method,m.version,EXISTS(SELECT 1 FROM memory_task_only rt WHERE rt.memory_id=m.id AND rt.inactive=1) AS task_inactive FROM project_entries e JOIN memories m ON m.id=e.ref_id AND m.user_id=e.user_id
             WHERE e.task_id=:task AND e.kind='link' AND {where}"""
    if query:
        keys=sorted(index.terms(query))[:64]
        if not keys:
            return []
        params=index.listed_values(args,"q",keys)
        sql+=f""" AND m.id IN (SELECT memory_id FROM memory_terms WHERE user_id=:user AND term IN ({params})
                 GROUP BY memory_id HAVING count(*)>=:minimum)"""
        args["minimum"]=min(2,len(keys))
        if task_labels.needs_literal(query):
            sql+=" AND instr(lower(m.topic||' '||m.text||' '||coalesce(m.method,'')),lower(:literal))>0"
            args["literal"]=query
    sql+=" ORDER BY m.occurred_on DESC,m.updated_at DESC"
    if client["role"]!="owner":
        sql+=" LIMIT 6"
    return [dict(r) for r in db.execute(sql,args)]


def context(db,client,header,query,facets=None,explain=False):
    facets=practice.filters(facets)
    if facets and not query:
        query=next(iter(facets.values()))
    query=query.strip()
    ident=header["id"]
    today=date.today().isoformat()
    result=dict(task=header,progress=None,attempts=[],materials=[],history=[],
                linked=linked(db,client,ident,query))
    # Closure is a lifecycle decision. A cancelled task may still have open stages.
    result["lifecycle"]={"ended":header["status"]=="done","goal_achievement":"unverified"}
    result["milestones"]=[dict(r) for r in db.execute(f"""SELECT id,title,milestone_state,due_on
        FROM project_entries WHERE {MILESTONE_ACTUAL} AND milestone_state!='done'
        ORDER BY milestone_state='active' DESC,due_on='',due_on,updated_at DESC,id LIMIT 2""",
        (ident,today,len(MILESTONE_SUGGESTION),MILESTONE_SUGGESTION))]
    row=db.execute("""SELECT id,title,body,occurred_on,next_step FROM project_entries
        WHERE task_id=? AND kind='progress' AND occurred_on<=?
        ORDER BY occurred_on DESC,updated_at DESC LIMIT 1""",(ident,today)).fetchone()
    if row:
        result["progress"]=dict(row)
    if not query:
        result["attempts"]=practice.latest(db,ident,date.fromisoformat(today))
        result["ability_changes"]=practice.changes(db,ident,date.fromisoformat(today))
        result["materials"]=[dict(r) for r in db.execute("""SELECT id,title,source,occurred_on,edition,valid_until FROM project_entries
            WHERE task_id=? AND kind='material' AND occurred_on<=? AND (valid_until='' OR valid_until>=?)
            ORDER BY occurred_on DESC,updated_at DESC LIMIT 4""",(ident,today,today))]
        return result
    match=fts_match(ident,[query])
    result["attempts"]=practice.search(db,ident,date.fromisoformat(today),query,match,facets)
    result["ability_changes"]=practice.changes(db,ident,date.fromisoformat(today),query,result["attempts"],facets)
    result["materials"]=passages(db,ident,today,query,"material",explain=explain)
    if client["role"]=="owner":
        result["milestone_hits"]=passages(db,ident,today,query,"milestone")
    result["history"]=passages(db,ident,today,query,"progress",row["id"] if row else None)
    return result


def fts_match(task_id,terms):
    # Only tokenizer output enters the expression. Round-robin across long aliases.
    parts=[sorted(index.terms(t)) for t in terms]
    keys=list(dict.fromkeys(k for group in zip_longest(*parts) for k in group if k))[:64]
    if not keys:
        return None
    return 'task:"'+task_id+'" AND {heading words}:('+" OR ".join('"'+k+'"' for k in keys)+')'


def passages(db,ident,today,query,kind,exclude=None,explain=False):
    names=[query]
    if kind=="material":
        names.extend(task_labels.equivalent_terms(task_labels.load(db,ident),query))
    match=fts_match(ident,names)
    if not match:
        return []
    keys=index.terms(query)
    literal=task_labels.needs_literal(query)
    ranked={}
    for hit in db.execute("""SELECT e.id,e.version,e.title,e.source,e.occurred_on,e.next_step,e.edition,e.valid_until,e.milestone_state,e.due_on,f.part,f.excerpt
            FROM project_search f JOIN project_entries e ON e.id=f.entry
            WHERE project_search MATCH :match AND e.task_id=:task AND e.kind=:kind AND e.occurred_on<=:today AND (e.valid_until='' OR e.valid_until>=:today)
            ORDER BY bm25(project_search,0,0,0,4,1),e.occurred_on DESC,f.rowid LIMIT 80""",
            dict(match=match,task=ident,kind=kind,today=today)):
        if hit["id"]==exclude:
            continue
        title,excerpt=(hit["title"]+" "+hit["next_step"]+" "+hit["edition"]).casefold(),hit["excerpt"].casefold()
        term=next((name for name in names if name.casefold() in excerpt),None)
        score=4 if term==query else 3
        if not term:
            term=next((name for name in names if name.casefold() in title),None)
            score=2 if term==query else 1
        if not term:
            if literal or len(keys & index.terms(title+" "+excerpt))<min(2,len(keys)):
                continue
            score=0
        if explain:
            if teaching.administrative(dict(hit),query):
                continue
            if teaching.ACADEMIC.search(hit["title"]):
                score+=0.3
        if hit["id"] not in ranked or ranked[hit["id"]][0]<score:
            item=dict(hit)
            if term and term!=query:
                item["matched_term"]=term
            ranked[hit["id"]]=(score,item)
    count=2 if kind=="material" else 4 if kind=="milestone" else 1
    return [v for _,v in sorted(ranked.values(),key=lambda pair:-pair[0])[:count]]


def inspect_task(lib,ident,query,facets=None):
    query=focus(query)
    if facets and not query:
        query=next(iter(practice.filters(facets).values()))
    with lib.connection() as db:
        db.execute("BEGIN")
        result=context(db,OWNER,task(db,ident),query,facets)
        result["milestone_progress"]=milestone_progress(db,ident)
        links=linked(db,OWNER,ident) if query else result["linked"]
        result["linked_summary"]=dict(total=len(links),items=[
            {k:r[k] for k in ("id","version","topic","occurred_on")} for r in links[:4]])
        if not query:
            result["entries"]=[dict(r) for r in db.execute("""
                SELECT e.id,kind,title,substr(body,1,220) AS preview,source,approach,gap,stage,
                occurred_on,updated_at,version,app,next_step,milestone_state,due_on,edition,valid_until,e.knowledge,e.ability,e.method,e.family,review,g.group_id
                FROM project_entries e LEFT JOIN project_groups g ON e.id=g.id
                WHERE e.task_id=? AND kind!='link' ORDER BY occurred_on DESC,updated_at DESC""",(ident,))]
            practice.annotate(result["entries"],date.today())
    return supplement(lib,OWNER,result,query,"general") if query else result


def writable(header,client):
    if client["role"] not in ("writer","owner"):
        raise Problem(403,"只读连接不能写入")
    if client["role"]!="owner" and header["status"]!="active":
        raise Problem(409,"任务已暂停或完成")


def save_entry(db,client,header,data,old=None):
    writable(header,client)
    if data.get("kind")=="milestone":
        data=prepare_stage(db,header,data,old)
    elif data.get("parent_id"):
        raise Problem(400,"仅阶段可以设置所属阶段")
    if old and old["kind"]=="milestone" and data.get("kind")!="milestone" and stage_children(db,header["id"],old["id"]):
        raise Problem(409,"请先移除该阶段的小进度")
    values=content(data)
    if values["kind"]=="material" and values["body"]==local_materials.MARKER and client["role"]!="owner":
        raise Problem(403,"仅本人可登记本机资料文件。")
    if values["kind"]=="milestone" and values["milestone_state"]=="done":
        if (not completion_evidence(values["body"]) or
            (old and old["milestone_state"]!="done" and old["body"]==values["body"])):
            raise Problem(400,"请提供实际完成依据，不能把计划直接标记完成")
    ident=header["id"]
    if old and "link" in (old["kind"],values["kind"]):
        raise Problem(400,"请单独添加或解除关联")
    if values["kind"]=="link":
        # The owner may explicitly reattach an expired task-only memory to a
        # new task. AI cannot use this path to read or revive inactive records.
        where,args=index.scope(client,date.today().isoformat(),None,None,include_task_history=True)
        args["ref"]=values["ref_id"]
        if client["role"]!="owner":
            _task_writer(db,client)
        memory=db.execute(f"SELECT m.version FROM memories m WHERE m.id=:ref AND {where}",args).fetchone()
        if not memory:
            raise Problem(404,"请选择仍有效且可访问的本人记忆")
        if client["role"]!="owner" and data.get("ref_version") is None:
            raise Problem(409,"请先通过 recall 核对记忆，再填写 ref_version")
        if data.get("ref_version") is not None and (type(data["ref_version"]) is not int
                or memory["version"]!=data["ref_version"]):
            raise Problem(409,"记忆已更新，请重新核对原文")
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
    if re.search(r"(?:请勿|别|不要|不用|禁止|不希望被)(?:把.{0,15}?)?"
                 r"(?:保存|记下|记录|记住|写入|存进|存入|[记存](?:到|入|进|了|吧|啦|[，。！？,!?]|$))",text.strip()):
        raise Problem(400,"原文包含不记录要求，请跳过，不要改写后重试")
    text=text.strip()
    if re.match(r"^(?:请问|你(?:认为|觉得|猜)|(?:你)?(?:能不能|可以|能否|能|可否)(?:帮我|告诉我|解释|讲解|教我)).*[?？]$",text):
        raise Problem(400,"单纯的提问不写入，请跳过")
    if kind in ("attempt","progress","milestone","exercise","skill") and re.match(
            r"^(?!我).{0,12}(?:演讲|播客|访谈|采访|文章|博客|攻略|书中|教材|公告|手册).{0,12}"
            r"(?:写道|写着|提到|建议|指出|介绍|说|规定)",text):
        raise Problem(400,"原文可能在引用外部经历。核对叙述人和来源，不要把他人的经历当作本人表现。",code="review_source")
    if kind in ("preference","material") and re.search(
            r"(?:替|帮|给).{1,8}(?:挑|选|买|订).{0,12}(?:他|她|对方).{0,5}(?:偏好|喜欢|爱|中意)",text):
        raise Problem(400,"代购要求不能写成长期偏好或参考资料，请跳过")
    if kind=="preference" and re.search(
        r"只限|仅限|就这次|仅这次|临时|[?？]$|"
        r"(?:他|她|同学|同事|朋友|家人|室友|同桌|客户|爸爸|妈妈|父亲|母亲|哥哥|弟弟|姐姐|妹妹|[表堂][兄弟姐妹])"
        r"(?:们)?(?:一直|比较|特别|平时|很|更|最|不|偏){0,3}(?:喜欢|中意|偏好|爱|青睐)",text.strip()):
        raise Problem(400,"原文含临时或他人偏好，不能作为本人长期偏好写入")


def guard_stage(text,stage):
    """Return contradictions to the writer. Never infer a replacement stage."""
    if not stage:
        return
    text=text.strip()
    if text.startswith("【") and any(text.startswith("【"+s+"】") and stage!=s for s in STAGES):
        raise Problem(400,"原记录与提交的作答阶段不一致")
    if stage not in ("看过答案","独立完成"):
        return
    help_then_success=re.search(
        r"(?:同伴|同学|教练|导师|老师|师傅|助教|师[兄姐弟妹]|同桌|客服|队友|别人)"
        r"(?:先|又|刚才)?(?:提醒|建议|让我|点出|指出|提示|告诉|教我|指导)"
        r"[^。！？\n]{0,42}(?:照做|才|之后|以后|终于|改好|成功|通过|做对|算出|解决)",text)
    if stage=="看过答案":
        if re.search(r"(?:没有|没|并未|未曾)(?:看过?|读过?)(?:完整|标准|参考)?(?:答案|解析|解法|题解)",text):
            raise Problem(400,"原文否认看过答案，请核对阶段")
        if not re.search(r"答案|参考|示范|演示|解析|解法|解答|实现|视频|成品|范文|题解|完整|示例|看[了过完]|照抄|讲解",text):
            raise Problem(400,"缺少看过解答的依据，请核对阶段，依据不足时只记过程")
    elif help_then_success or re.search(
            r"只看[了过]?(?:完整|参考)?(?:答案|解析|解法|题解)[^。！？\n]{0,16}(?:没|未)(?:有)?(?:自己|亲自)?(?:动手|做|算|写|尝试)|"
            r"(?:得|必须|要靠)(?:看|用)?(?:提示|答案|讲解)才(?:能|会)|"
            r"(?:提示|告诉|提醒|指出)[^。！？\n]{0,26}才(?:会|做|写|算|解|成功|完成)|"
            r"(?:老师|同学|同桌|教练|师傅|助手)[^。！？\n]{0,8}(?:告诉|给|指出)[^。！？\n]{0,12}关键|"
            r"(?:我|这次|最终|仍然|还是)(?:没有|没|未能)(?:独立|自己)?(?:做出来|做对|完成|解出来|算出来)",text):
        raise Problem(400,"作答证据与独立完成冲突，请核对，不确定时只留过程记录")


RECHECK = ("未写入。仅根据原始消息核对一次，不能补事实或改写原文绕过检查。"
           "有充分证据才用同一 source_id 重试。仍不确定、用户拒绝保存或只是在提问时跳过。")


def validate_submission(data):
    kind=data.get("kind")
    if kind=="link":
        return
    text=data.get("body","")
    guard_write(text,kind)
    if data.get("next_step"):
        guard_write(string(data,"next_step",320),kind)
    if kind=="attempt":
        try:
            guard_stage(text,data.get("stage"))
            if data.get("stage")=="看过答案" and data.get("method"):
                raise Problem(400,"只看过答案时请将本人实际使用的方法留空，保留原话和真实阶段")
            if data.get("method") and re.search(
                    r"(?:^|[。！？])我?(?:还没(?:有)?(?:试过?|动手|做过?)|"
                    r"(?:计划|准备|打算)(?:明天|下周|以后|下次|过几天)(?:试试?|尝试|动手)(?:这个方法|一下)?)"
                    r"[。！]?$",text.strip()):
                raise Problem(400,"原文末尾说尚未尝试或计划再做，请核对本人实际行动。只有计划时不要记录为已使用的方法")
        except Problem as err:
            raise Problem(400,str(err),code="review_stage") from err


def review_notice(error):
    code=(error.issue or {}).get("code")
    if code not in ("review_source","review_stage"):
        raise error
    return {"created":False,"status":code,"reason":str(error),"next":RECHECK}


def record(lib,client,run,data):
    with lib.connection(write=True) as db:
        header=resolve(db,client,run)
        writable(header,client)
        validate_submission(data)
        result=save_entry(db,client,header,data)
        from .backup import snapshot
        snapshot(db)  # Roll back if the expanded vault would exceed its backup limit.
        return result


def _task_writer(db,client):
    # Check again in the write transaction, not only when the MCP is opened.
    if client["role"]!="writer" or not db.execute(
        "SELECT 1 FROM workspace_grants WHERE id=? AND role='writer' AND active=1",
        (client["app"],)).fetchone():
        raise Problem(403,"Write access required")


def create_from_ai(lib,client,data):
    """Create a real task, granting only its originating writer access."""
    source=string(data,"source_id",200)
    occurred=day(data,"occurred_on")
    raw=data.get("milestones",[])
    if not isinstance(raw,list) or len(raw)>50:
        raise Problem(400,"Provide at most 50 milestones per request")
    req=fields(data)
    ident="T"+sha256((client["app"]+"\0"+source).encode()).hexdigest()[:12].upper()
    prefix="create:"+sha256(source.encode()).hexdigest()+":"
    entries=[]
    for i,item in enumerate(raw):
        if not isinstance(item,dict) or set(item)-{"title","body","milestone_state","due_on"}:
            raise Problem(400,"Invalid milestone fields")
        if item.get("milestone_state")=="done":
            raise Problem(400,"Create a milestone before marking it done with evidence")
        entry=dict(item,kind="milestone",occurred_on=occurred,
                   source_id=prefix+str(i))
        entries.append((entry,content(entry)))  # Validate all before any write.
    with lib.connection(write=True) as db:
        _task_writer(db,client)
        old=db.execute("SELECT 1 FROM projects WHERE id=?",(ident,)).fetchone()
        if old:
            header=task(db,ident,client)
            if any(header.get(k)!=v for k,v in req.items() if k!="label_rules"):
                raise Problem(409,"Creation request conflicts with existing task; use task_update")
            for entry,expected in entries:
                prior=db.execute("SELECT * FROM project_entries WHERE task_id=? AND app=? AND source_id=?",
                                 (ident,client["app"],entry["source_id"])).fetchone()
                if not prior or any(prior[k]!=v for k,v in expected.items()):
                    raise Problem(409,"Creation request conflicts with existing milestone")
            count=db.execute("SELECT count(*) FROM project_entries WHERE task_id=? AND app=? AND kind='milestone' AND substr(source_id,1,?)=?",
                             (ident,client["app"],len(prefix),prefix)).fetchone()[0]
            if count!=len(entries):
                raise Problem(409,"Creation request conflicts with existing milestones")
            # Additional milestones may have been appended since creation.
            return {"task_id":ident,"created":False,"version":header["version"],
                    "status":"saved","milestones":len(entries)}
        header=manage(db,"POST",dict(req,readers=[client["app"]]),new_id=ident)
        # A newly created task is active; paused/done tasks do not accept writes.
        for entry,_ in entries:
            save_entry(db,client,header,entry)
        from .backup import snapshot
        snapshot(db)
        return {"task_id":ident,"created":True,"version":header["version"],
                "status":"saved","milestones":len(entries)}


def update_from_ai(lib,client,ident,version,changes):
    """Optimistic edit of an explicitly accessible task; never change its shares."""
    if not changes or set(changes)-{"title","goal","status","target_on"}:
        raise Problem(400,"Provide task fields to update")
    with lib.connection(write=True) as db:
        _task_writer(db,client)
        header=task(db,ident,client)
        check_version(header,{"version":version})
        owner=task(db,ident)
        result=manage(db,"PATCH",dict(owner,**changes))
        from .backup import snapshot
        snapshot(db)
        return {"task_id":ident,"version":result["version"],"status":"saved"}


def list_milestones(lib,client,ident,offset=0):
    if type(offset) is not int or not 0<=offset<=2**31-1:
        raise Problem(400,"Invalid offset")
    with lib.connection() as db:
        header=task(db,ident,client)
        rows=[dict(r) for r in db.execute(
            "SELECT id,title,body,milestone_state,due_on,version FROM project_entries WHERE task_id=? AND kind='milestone' AND occurred_on<=? ORDER BY rowid LIMIT 21 OFFSET ?",
            (ident,date.today().isoformat(),offset))]
        for row in rows:
            if len(row["body"])>600:
                row["body"]=row["body"][:600]
                row["body_truncated"]=True
        return {"task_id":ident,"version":header["version"],"milestones":rows[:20],
                "next_offset":offset+20 if len(rows)>20 else None}


def set_milestone_from_ai(lib,client,ident,entry_id,version,state,evidence):
    if state=="done" and not evidence.strip():
        raise Problem(400,"Mark done only with concrete completion evidence")
    if len(evidence)>2000:
        raise Problem(400,"Evidence too long")
    with lib.connection(write=True) as db:
        _task_writer(db,client)
        header=task(db,ident,client)
        writable(header,client)
        old=db.execute("SELECT * FROM project_entries WHERE task_id=? AND id=? AND kind='milestone'",
                       (ident,entry_id)).fetchone()
        check_version(old,{"version":version})
        body=old["body"]
        if evidence.strip():
            body+="\n\n完成或状态变更依据："+evidence.strip()
        result=save_entry(db,client,header,dict(kind="milestone",title=old["title"],body=body,
            occurred_on=old["occurred_on"],due_on=old["due_on"],milestone_state=state),old)
        from .backup import snapshot
        snapshot(db)
        return {**result,"task_id":ident,"status":"saved","milestone_state":state}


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


def material_file_action(lib,data,extract=False):
    """Explicit owner UI call: download only the saved, current material reference."""
    from . import material_files
    import zipfile
    if not isinstance(data,dict) or set(data)!={"task_id","id","version"} or type(data.get("version")) is not int:
        raise Problem(400,"请选择已保存的任务资料")
    task_id=string(data,"task_id",32)
    ident=string(data,"id",64)
    def selected():
        with lib.connection() as db:
            row=db.execute("""SELECT e.* FROM project_entries e JOIN projects p ON p.id=e.task_id
                WHERE e.id=? AND e.task_id=? AND e.kind='material' AND e.user_id='local' AND p.user_id='local'""",
                (ident,task_id)).fetchone()
            check_version(row,data)
            return dict(row)
    old=selected()
    try:
        url=material_files.validate_url(old["source"])
        version,digest=material_files.file_version_and_hash(old["edition"] or "")
        root=lib.vault.home/"material-files"
        if root.is_symlink():raise ValueError("Unexpected cache link")
        root.mkdir(parents=True,exist_ok=True)
        obj=material_files.download_to_cache(url,root,version=version,expected_sha256=digest)
    except (ValueError,OSError,material_files.http.client.HTTPException):
        raise Problem(400,"无法下载资料：请检查直接 HTTPS 地址、文件大小、网络及校验值。原记录不受影响。")
    # A changed source, title, or version cannot silently publish the previous result.
    current=selected()
    if any(current[k]!=old[k] for k in ("source","edition","title")):
        raise Problem(409,"资料已变更，请刷新后再操作")
    try:
        if extract:
            path=material_files.extracted_folder(root,obj)
        else:
            path=material_files.visible_file(root,obj,old["title"],url)
        return {"path":str(path),"sha256":obj.name,"bytes":obj.stat().st_size,
                "can_extract":zipfile.is_zipfile(obj),"extracted":extract}
    except (ValueError,OSError,zipfile.BadZipFile,RuntimeError):
        raise Problem(400,"无法保存或安全解压资料，请检查文件格式及本地空间。原记录不受影响。")




def dispatch(lib,verb,path,data):
    if verb=="POST" and path.startswith("/projects/local-materials/"):
        return local_materials.dispatch(lib,path,data)
    if (verb,path) in (("POST","/projects/material-download"),("POST","/projects/material-extract")):
        return material_file_action(lib,data,extract=path.endswith("extract"))
    if (verb,path)==("POST","/projects/labels"):
        with lib.connection() as db:
            db.execute("BEGIN")
            ident=task(db,string(data,"task_id",32))["id"]
            return {k:practice.suggestions(db,ident,date.today(),k) for k in practice.FACETS}
    if (verb,path)==("POST","/projects/extract"):
        return extract(data)
    if (verb,path)==("POST","/projects/handoff"):
        return handoff_preview(lib,data,date.today())
    if (verb,path)==("POST","/projects/stage-children"):
        return owner_stage_children(lib,string(data,"task_id",32),string(data,"parent_id",32),data.get("offset",0))
    if (verb,path)==("POST","/projects/milestone-page"):
        return owner_milestone_page(lib,string(data,"task_id",32),data.get("offset",0))
    if (verb,path)==("POST","/projects/view"):
        return inspect_task(lib,string(data,"task_id",32),data.get("query",""),data.get("facets"))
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
                if old["kind"]=="milestone" and stage_children(db,ident,old["id"]):
                    raise Problem(409,"请先删除该阶段的小进度")
                if old["kind"]=="link":
                    from .task_cloud import remember_unlink
                    remember_unlink(db,old["id"])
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

def manage(db,verb,data,*,new_id=None):
    if verb not in ("POST","PATCH","DELETE"):
        raise Problem(400,"操作无效")
    if verb=="POST":
        ident=new_id or "T"+uuid4().hex[:12].upper()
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
    if verb=="PATCH" and "label_rules" not in data:
        data=dict(data,label_rules=old["label_rules"])
    if verb=="PATCH" and "target_on" not in data:
        data=dict(data,target_on=old["target_on"])
    row=dict(fields(data),id=ident,version=version,updated_at=now())
    db.execute("""INSERT INTO projects(id,title,goal,status,version,updated_at,label_rules,target_on)
        VALUES (:id,:title,:goal,:status,:version,:updated_at,:label_rules,:target_on)
        ON CONFLICT(id) DO UPDATE SET title=:title,goal=:goal,status=:status,
        version=:version,updated_at=:updated_at,label_rules=:label_rules,target_on=:target_on""",row)
    if verb=="PATCH" and old["label_rules"]!=row["label_rules"]:
        practice.rebuild(db,ident)
    db.execute("DELETE FROM project_access WHERE task_id=?",(ident,))
    db.executemany("INSERT INTO project_access VALUES (?,?)",((ident,a) for a in set(readers)))
    db.execute("""DELETE FROM project_runs WHERE task_id=? AND app NOT IN
               (SELECT app FROM project_access WHERE task_id=?) AND app NOT IN
               (SELECT id FROM workspace_grants WHERE active=1 AND task_access=1)""",(ident,ident))
    return task(db,ident)


def remember_linked(lib, client, run, data, validate_new=None):
    """Write an explicitly associated self memory and its task edge atomically.

    A run belongs to the calling app, not merely to a matching task title.
    No permission is expanded. Failure rolls back the memory as well as the edge.
    """
    if data.get("subject")!="self":
        raise Problem(400,"仅可关联本人记忆")
    with lib.connection(write=True) as db:
        _task_writer(db,client)
        header=resolve(db,client,run)
        writable(header,client)
        created,row=lib.create(data,client,transaction=db,validate_new=validate_new)
        edge=save_entry(db,client,header,dict(kind="link",source_id="memory-link:"+row["id"],
            occurred_on=data["occurred_on"],ref_id=row["id"],ref_version=row["version"]))
        from .backup import snapshot
        snapshot(db)
        return created,row,edge,header["id"]
