"""Derive views from visible evidence. Never infer a trait or mark someone as proficient."""
import json
import re
from datetime import date
from pathlib import Path
from .transfer import GUIDE, QUESTIONS

RULES = [(label, re.compile(a), re.compile(b)) for label,a,b in
         json.loads(Path(__file__).with_name("web").joinpath("methods.json").read_text(encoding="utf8"))]
STAGE = re.compile(r"^【(独立完成|提示后完成|仍有疑问|看过答案|过程记录)】")
FACETS = ("skill","goal","time","constraint","background","decision")


def patterns(text):
    if not text:
        return set()
    if text.strip() in GUIDE:
        return {text.strip()}
    return {name for name,a,b in RULES if a.search(text) and b.search(text)}


def question_patterns(text):
    # A problem can suggest an approach. It is never evidence of using it.
    return patterns(text) | {name for name,a,b in QUESTIONS if a.search(text) and b.search(text)}


def summary(rows, today):
    attempts = []
    for r in rows:
        match = STAGE.match(r["text"])
        if match:
            attempts.append((r["occurred_on"], match[1]))
    if not attempts:
        return None
    latest = max(day for day,_ in attempts)
    stages = sorted({stage for day,stage in attempts if day == latest})
    days = sorted({day for day,stage in attempts if stage == "独立完成"})
    elapsed = (today-date.fromisoformat(days[-1])).days if days else None
    return dict(attempts=len(attempts), independent_days=len(days), last_independent=days[-1] if days else None,
                days_since_independent=elapsed, latest=latest, latest_stages=stages,
                needs_review=not days or elapsed>90 or stages != ["独立完成"])


def annotate(db, client, rows, today):
    from .index import scope
    keys = {(r["topic_id"],r["fact_key"]) for r in rows if r["kind"] in ("exercise","skill")
            and r.get("fact_key") and r.get("topic_id")}
    if not keys:
        return
    where,args=scope(client,today.isoformat(),None)
    grouped={}
    for i,(topic,key) in enumerate(sorted(keys)):
        args[f"t{i}"],args[f"k{i}"]=topic,key
        grouped[topic,key]=[]
    pairs=",".join(f"(:t{i},:k{i})" for i in range(len(keys)))
    for item in db.execute(f"""WITH wanted(topic_id,fact_key) AS (VALUES {pairs})
        SELECT m.topic_id,m.fact_key,m.occurred_on,substr(m.text,1,12) AS text
        FROM wanted w JOIN memories m ON w.topic_id=m.topic_id AND w.fact_key=m.fact_key
        WHERE m.kind='exercise' AND {where}""",args):
        grouped[item["topic_id"],item["fact_key"]].append(item)
    histories={k:summary(items,today) for k,items in grouped.items()}
    for r in rows:
        evidence=histories.get((r.get("topic_id"),r.get("fact_key")))
        if evidence and r["kind"] in ("exercise","skill"):
            r["practice"]=evidence


# A complete help phrase can end a clause even when the question continues.
HELP_PREFIX = re.compile(r"^(?:(?:请问|我想请教|请教一下|请帮我看看|帮我看看|能不能帮我|麻烦帮我|请帮我|帮帮我)[\s，,：:]*)+")
HELP_CLAUSE = re.compile(
    r"(?:(?:我)?(?:不知道|想知道)?(?:应该|该|要)?(?:怎么|怎样|如何)"
    r"(?:办|做|画|写|解|算|学|读|理解)(?:才对|才好|比较好)?"
    r"|有什么(?:思路|建议)|(?:能不能|能|可以)(?:教教我|讲讲|讲一下|解释一下)|求助|谢谢)"
    r"[吗呢啊呀吧嘛啦呐]*(?=\s*(?:$|[，,、；;。！？!?]))"
)

def direct_text_score(query, row):
    from .index import required_text_terms, terms
    # A topic match alone cannot establish which skill the user is asking about.
    content = HELP_PREFIX.sub("", query.strip(" \t\r\n。！？!?"))
    content = HELP_CLAUSE.sub(" ", content).strip(" \t\r\n，,：:；;。！？!?、")
    requested = terms(content) - terms(row["topic"])
    body = STAGE.sub("", row["text"], count=1) if row["kind"] == "exercise" else row["text"]
    matched = len(requested & terms(body))
    return matched if matched >= required_text_terms(content) else 0


def direct_practice(query, row):
    return (row["kind"] == "exercise" and (row.get("fact_key") or "").startswith("skill.")
            and direct_text_score(query, row) > 0)


def enrich(db, client, hits, task, limit, topic, kinds, *, practice_query=None):
    """Attach context only after a visible, relevant anchor. Explicit scopes stay hard."""
    from .index import scope
    from .store import public
    today=date.today()
    if hits and task in ("plan","explain"):
        exercise = hits[0] if practice_query and direct_practice(practice_query, hits[0]) else None
        anchor=exercise or next((r for r in hits if not r["reason"].startswith("向量相近")),None)
        if anchor:
            predicate,args=scope(client,today.isoformat(),None)
            args.update(anchor=anchor["topic_id"],global_ok=topic is None,
                        skill_key=exercise["fact_key"] if exercise else None)
            # Never pull another course's skills or a general goal into a specific course.
            sql=f"""WITH ranked AS (
                SELECT m.id,ROW_NUMBER() OVER (PARTITION BY m.kind ORDER BY
                    (m.topic_id=:anchor) DESC,m.occurred_on DESC,m.rowid DESC) AS pos
                FROM memories m WHERE {predicate} AND m.kind IN
                    ('skill','time','constraint','background','goal','decision')
                AND (:skill_key IS NULL OR m.kind!='skill' OR m.fact_key=:skill_key)
                AND (m.topic_id=:anchor OR (:global_ok AND m.kind IN ('background','time','constraint')
                    AND m.fact_key GLOB 'profile.global.*'))
            ) SELECT m.* FROM ranked r JOIN memories m ON r.id=m.id WHERE pos=1"""
            extra=[]
            for raw in db.execute(sql,args):
                r=public(raw)
                if r["kind"] in kinds:
                    r["reason"]="同主题档案" if r["topic_id"]==anchor["topic_id"] else "明确标记的通用档案"
                    extra.append(r)
            by_kind={r["kind"]:r for r in extra}
            preferred=[]
            if exercise:
                preferred.append(exercise)
                foundation=by_kind.pop("skill",None)
                if foundation:
                    foundation["reason"]="同主题同技能标签"
                    preferred.append(foundation)
                hits=[r for r in hits if r["kind"]!="skill" or direct_text_score(practice_query,r)]
            for r in reversed(hits):
                if r["topic_id"]==anchor["topic_id"]:
                    by_kind[r["kind"]]=r
            selected=preferred+[by_kind[k] for k in kinds if k in by_kind]
            if exercise:
                by_id={}
                for row in selected+hits:
                    by_id.setdefault(row["id"],row)
                hits=list(by_id.values())
            else:
                hits=selected+[r for r in hits if r not in selected]
    hits=hits[:limit]
    annotate(db,client,hits,today)
    return hits


def preference_context(db, client, hits, limit, topic):
    """Attach authorized, current preferences to a directly matched topic.

    A preference need not repeat the words in the question. Do not use a
    vector-only match as an anchor, or infer global scope from similar wording.
    """
    from .index import scope
    from .store import public, date as store_date
    anchor = next((r for r in hits if not r["reason"].startswith("向量相近")), None)
    if not anchor or limit < 2:
        return hits[:limit]
    predicate, args = scope(client, store_date.today().isoformat(), None)
    args["anchor"] = anchor["topic_id"]
    rows = db.execute(f"""SELECT m.* FROM memories m WHERE {predicate}
        AND m.kind='preference' AND (m.topic_id=:anchor OR
             coalesce(m.fact_key,'') GLOB 'preference.global.*')
        ORDER BY (m.topic_id=:anchor) DESC,m.occurred_on DESC,m.rowid DESC""", args)
    existing = {r["id"] for r in hits}
    preferences = []
    for raw in rows:
        if raw["id"] in existing:
            continue
        row = public(raw)
        row["reason"] = "同主题偏好" if row["topic_id"] == anchor["topic_id"] else "明确标记的通用偏好"
        preferences.append(row)
        if len(preferences) == min(2, limit - 1):
            break
    # Keep the strongest direct match; reserve bounded space for context.
    ordered = [anchor] + preferences + [r for r in hits if r["id"] != anchor["id"]]
    return ordered[:limit]
