"""Select evidence for a single teaching turn. Never persist a rating or draft a lesson."""
from datetime import date
import json
import re

from . import index, practice, prerequisites

EXPLAIN_LIMIT=1200
OPEN_LIMIT=1500
TEACHING_TOPIC=re.compile(r"(?:我的|通用|个人|全局)?(?:教学|讲解|讲题|辅导|学习诊断|学习)(?:偏好|方式|风格|习惯|要求)?")
ADMIN=re.compile(r"征订|报名地点|印务|开票信息|(?:章节|目录|版面)排版|(?:打印|排版|复印|装订|快递)(?:费|报价|价格|与征订)")
ACADEMIC=re.compile(r"定义|定理|例题|证明|评分|考纲|题解|步骤|原理|教材|规则|要求|方法")


def size(data):
    return len(json.dumps(data,ensure_ascii=False,separators=(",",":")))


def matches(query,text):
    terms=index.terms(query)
    return bool(terms and (query.casefold() in text.casefold() or
                len(terms & index.terms(text))>=max(2,(len(terms)+1)//2)))


def preference_applies(topic,query,task):
    topic=topic.strip()
    if TEACHING_TOPIC.fullmatch(topic):
        return True
    subject=re.sub(r"(?:教学|讲解|讲题|学习诊断|学习|偏好|方式|要求|风格|习惯|[ ·｜/])","",topic)
    return len(subject)>=2 and subject.casefold() in (query+" "+task["title"]).casefold()


def task_list(db,client,offset):
    # No task body, grants or long goals in discovery. Bound escaped JSON as well as row count.
    rows=db.execute("""SELECT p.id,p.title,p.goal,p.status FROM projects p
        JOIN project_access a ON p.id=a.task_id WHERE a.app=?
        ORDER BY p.status='active' DESC,p.updated_at DESC,p.id LIMIT 7 OFFSET ?""",(client["app"],offset))
    out={"tasks":[]}
    for row in rows:
        item=pick(dict(row),dict(id=0,title=54,goal=65,status=0))
        if len(out["tasks"])>=6 or size(out)+size(item)+32>OPEN_LIMIT:
            out["next_offset"]=offset+len(out["tasks"])
            break
        out["tasks"].append(item)
    return out


def global_stage(db,client):
    where,args=index.scope(client,date.today().isoformat(),None)
    row=db.execute(f"""SELECT m.id,m.kind,m.topic,m.text,m.occurred_on FROM memories m
        WHERE m.kind='background' AND m.fact_key='profile.global.stage' AND {where}
        ORDER BY m.occurred_on DESC,m.rowid DESC LIMIT 1""",args).fetchone()
    return dict(row) if row else None


def linked_basics(db,client,ident):
    # The task owner's explicit links anchor prerequisites even when the new cue has no shared words.
    where,args=index.scope(client,date.today().isoformat(),None)
    return [dict(r) for r in db.execute(f"""SELECT m.id,m.topic,m.text,m.occurred_on,m.kind
        FROM project_entries e JOIN memories m ON m.id=e.ref_id
        WHERE e.task_id=:task AND e.kind='link' AND m.kind IN ('skill','background','preference','goal')
        AND {where} ORDER BY m.occurred_on DESC,m.rowid DESC LIMIT 12""",dict(args,task=ident))]


def clipped(text,limit,term=""):
    if len(text)<=limit:
        return text
    at=text.casefold().find(term.casefold()) if term else 0
    start=min(len(text)-limit,max(0,at-limit//4))
    return ("…" if start else "")+text[start:start+limit].strip()+("…" if start+limit<len(text) else "")


def pick(row,fields,query=""):
    result={}
    for key,cap in fields.items():
        value=row.get(key)
        if value not in ("",None):
            result[key]=clipped(value,cap,query) if cap else value
    return result


def administrative(row,query):
    text=" ".join(row.get(k,"") for k in ("title","excerpt","source","ability"))
    if re.search(r"打印|复印|印务|排版|征订|报名|开票|装订|快递",query):
        return False
    return bool(ADMIN.search(text) and not ACADEMIC.search(text))


def packet(result,query,stuck=False,opening=False):
    """Rank whole pieces before charging their serialized size. IDs stay intact for follow-up."""
    goal=result["task"]
    limit=OPEN_LIMIT if opening else EXPLAIN_LIMIT
    focus=result.get("focus")
    out=dict(run_id=result["run_id"],task=pick(goal,dict(id=0,title=48,goal=150,status=0,target_on=0)),
             progress=None,attempts=[],materials=[],milestones=[],history=[],ability_changes=[],linked=[],supplement=[])
    if focus:
        out["focus"]=focus
    # Bound even JSON-escaped control characters without cutting serialized records.
    while size(out)>limit-300:
        field=max(("goal","title"),key=lambda k:len(out["task"][k]))
        out["task"][field]=clipped(out["task"][field],max(1,len(out["task"][field])//2))

    def offer(key,item):
        if not item:
            return False
        prior=out[key]
        out[key]=item if key=="progress" else prior+[item]
        if size(out)<=limit:
            return True
        out[key]=prior
        return False

    def source(row):
        term=row.get("matched_term",query)
        ref=pick(row,dict(id=0,title=35,part=0,source=42,edition=28,valid_until=0,matched_term=35))
        for length in (140,80,42):
            if offer("materials",dict(ref,**pick(row,dict(excerpt=length),term))):
                return
        offer("materials",pick(row,dict(id=0,title=22,part=0,source=20,edition=16)))

    def attempt(row):
        stats=row.get("practice",{})
        fact=pick(row,dict(id=0,stage=0,occurred_on=0,knowledge=36,ability=32,gap=76))
        if stats:
            fact["practice"]=pick(stats,dict(independent_days=0,last_independent=0,needs_review=0,
                                            evidence_id=0,prior_gap=60))
        if stuck and row.get("stage") not in ("看过答案","过程记录"):
            fact.update(pick(row,dict(title=42,approach=85,method=40)))
        if not offer("attempts",fact):
            offer("attempts",pick(row,dict(id=0,stage=0,occurred_on=0,gap=52)))

    def progress():
        row=result.get("progress")
        if row and (opening or matches(query," ".join(row.get(k,"") for k in ("title","body","next_step")))):
            offer("progress",pick(row,dict(id=0,title=35,occurred_on=0,next_step=92,body=76),query))

    if focus:
        if focus["kind"]=="material":
            source(result["materials"][0])
        else:
            row=result["attempts"][0]
            for title,ability,gap in ((42,32,76),(24,32,32),(12,16,12)):
                if offer("attempts",pick(row,dict(id=0,title=title,occurred_on=0,ability=ability,stage=0,gap=gap))):
                    break
            else:
                offer("attempts",pick(row,dict(id=0,occurred_on=0,stage=0)))
    if opening:
        progress()
        for m in result["milestones"][:2]:
            offer("milestones",pick(m,dict(id=0,title=44,milestone_state=0,due_on=0)))
        if not focus:
            for change in result["ability_changes"][:1]:
                offer("ability_changes",pick(change,dict(knowledge=36,ability=32,gap=60,difficulty_on=0,
                    evidence_id=0,independent_days=0,state=0,last_independent=0,latest_id=0)))
        if not focus or focus["kind"]!="material":
            for row in result["materials"][:1 if focus else 2]:
                source(row)
        if not focus and not out["ability_changes"] and result["attempts"]:
            attempt(result["attempts"][0])
    else:
        rows=[r for r in result["attempts"] if not administrative(r,query)]
        if rows:
            attempt(rows[0])
        bases=result.get("prerequisites",[])
        docs=[r for r in result["materials"] if not administrative(r,query)]
        # The current source takes priority over an optional condition comparison.
        paired=len(bases)>1 and bases[1].get("condition_peer")
        if docs and bases and (paired or not prerequisites.difficulty(bases[0])):
            source(docs[0])
            docs=[]
        if bases:
            out["prerequisites"]=[]
            first=bases[0]
            # No excerpts, historical solutions or per-subject profile dump.
            if not offer("prerequisites",prerequisites.describe(first)):
                offer("prerequisites",prerequisites.describe(first,compact=True))
            if not out["prerequisites"]:
                del out["prerequisites"]
        if docs:
            source(docs[0])

    # Prefer one current skill and the user's own teaching preference, not every profile field.
    candidates=[(k,r) for k in ("linked","supplement") for r in result[k]]
    seen={r["id"] for r in result.get("prerequisites",[])}
    def ordinary(kind):
        ranked=candidates
        if kind in ("exercise","experience") and stuck:
            ranked=sorted(candidates,key=lambda pair:not (pair[1].get("method") and pair[1].get("stage")=="独立完成"))
        for section,row in ranked:
            if row["kind"]!=kind or row["id"] in seen:
                continue
            if kind=="preference" and not preference_applies(row["topic"],query,goal):
                continue
            if kind=="goal" and (not matches(query,row["topic"]) or matches(row["text"],goal["goal"])):
                continue
            if kind in ("exercise","experience"):
                if row["occurred_on"]<practice.cutoff(date.today()):
                    continue
                if not stuck and out["attempts"] and out["attempts"][0]["stage"]!="看过答案":
                    continue
                if not stuck and not row.get("stage") and not out["attempts"]:
                    continue
                if stuck and out["attempts"] and out["attempts"][0].get("approach"):
                    continue
            item=pick(row,dict(id=0,kind=0,occurred_on=0,topic=28,stage=0))
            if kind in ("exercise","experience"):
                if not stuck:
                    item.pop("topic",None)
                if stuck and row.get("stage")=="独立完成":
                    item.update(pick(row,dict(method=70,reason=40)))
                elif not row.get("stage"):
                    item["stage"]="未标注"
            else:
                item.update(pick(row,dict(text=100),query))
            if offer(section,item):
                seen.add(row["id"])
                return True
        return False

    ordinary("skill")
    if not opening:
        ordinary("preference")
        if len(bases)>1 and out.get("prerequisites"):
            second=bases[1]
            if paired:
                if not offer("prerequisites",prerequisites.describe(second)):
                    prior=out["prerequisites"]
                    out["prerequisites"]=[prerequisites.describe(bases[0],compact=True)]
                    if not offer("prerequisites",prerequisites.describe(second,compact=True)):
                        out["prerequisites"]=prior
            elif prerequisites.difficulty(second):
                offer("prerequisites",prerequisites.describe(second))
        for change in result["ability_changes"]:
            row=out["attempts"][0] if out["attempts"] else {}
            if change["evidence_id"]==row.get("id") and not change.get("latest_id"):
                continue
            delta=pick(change,dict(ability=30,knowledge=30,difficulty_on=0,independent_days=0,
                                   last_independent=0,state=0,evidence_id=0,latest_id=0))
            if change["gap"] and change["gap"] not in (row.get("gap"),row.get("practice",{}).get("prior_gap")):
                delta["gap"]=change["gap"][:60]
            offer("ability_changes",delta)
            break
        if not ordinary("exercise"):
            ordinary("experience")
    ordinary("background")
    if not opening:
        progress()
        for m in result["milestones"]:
            if matches(query,m["title"]):
                offer("milestones",pick(m,dict(id=0,title=44,milestone_state=0,due_on=0)))
                break
    if not opening or not focus:
        ordinary("goal")
    if opening and not focus:
        for row in result["linked"]:
            if row["id"] not in seen and row["kind"] in ("decision","constraint","time","goal","task"):
                offer("linked",pick(row,dict(id=0,kind=0,topic=28,text=90,occurred_on=0)))
                break
    if opening and focus:
        for section,row in candidates:
            if focus["kind"]=="attempt" and (row["kind"]=="exercise"
                    or (row["kind"]=="experience" and row.get("stage"))
                    or re.match(r"第\s*\d+\s*题",row["topic"])):
                continue
            if row["id"] not in seen and matches(query,row["text"]):
                offer(section,pick(row,dict(id=0,kind=0,topic=30,text=96,occurred_on=0),query))
                break
    return out
