"""Pick representative attempts without treating attempts as proof of lasting mastery."""
from collections import defaultdict
from datetime import date
from hashlib import sha256
import json
import unicodedata

from . import index
from .store import Problem, string

FACETS = ("knowledge", "ability", "method", "family")
DIFFICULTY = {"提示后完成", "仍有疑问"}
INACTIVE = {"archive":"手动归档", "resolved":"已解决"}


def initialize(db):
    # Derived local index only. Restores and old preview databases rebuild it from source.
    db.execute("""CREATE TABLE IF NOT EXISTS project_groups(
                  id TEXT PRIMARY KEY, task_id TEXT NOT NULL, group_id TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS by_family ON project_groups(task_id,group_id,id)")
    db.execute("""CREATE TRIGGER IF NOT EXISTS remove_group AFTER DELETE ON project_entries
                  BEGIN DELETE FROM project_groups WHERE id=OLD.id; END""")
    for row in db.execute("""SELECT e.* FROM project_entries e
            LEFT JOIN project_groups g ON g.id=e.id WHERE e.kind='attempt' AND g.id IS NULL"""):
        project(db,row)


def normalized(label):
    return unicodedata.normalize("NFC", " ".join(label.split()))


def project(db,row):
    # Without an explicit family, the same title alone is never a reason to hide a problem.
    identity=[normalized(row[key]) for key in FACETS]
    if not row["family"]:
        identity.extend((row["title"], row["body"]))
    group=sha256(json.dumps(identity,ensure_ascii=False).encode("utf8")).hexdigest()
    db.execute("INSERT OR REPLACE INTO project_groups VALUES (?,?,?)",
               (row["id"],row["task_id"],group))


def cutoff(today):
    year=today.year-3
    return today.replace(year=year,day=28 if (today.month,today.day)==(2,29) else today.day).isoformat()


def excluded(row,today):
    if row["occurred_on"]>today.isoformat():
        return "尚未发生"
    if row["review"] in INACTIVE:
        return INACTIVE[row["review"]]
    if row["review"]!="keep" and row["occurred_on"]<cutoff(today):
        return "超过三年"
    return ""


def summarize(rows,today):
    """Rows contain only visible, in-date attempts from one task and one family."""
    def rank(r):
        return (r["review"]=="keep",r["stage"] not in ("看过答案","过程记录"),
                r["occurred_on"],r["updated_at"],r["id"])
    representative=max(rows,key=rank)
    difficulties=[r for r in rows if r["stage"] in DIFFICULTY or r["gap"]]
    last=max(difficulties,key=lambda r:(r["occurred_on"],bool(r["gap"]),r["updated_at"],r["id"]),
             default=None)
    # No ordering is claimed within one day. A same-day retry can reflect the hint.
    days={r["occurred_on"] for r in rows if r["stage"]=="独立完成"
          and (not last or r["occurred_on"]>last["occurred_on"])}
    recent=max(days,default=None)
    stale=bool(recent and (today-date.fromisoformat(recent)).days>90)
    pending=bool(last and len(days)<2)
    stats={"independent_days":len(days),"needs_review":len(days)<2 or stale,
           "attempts":len(rows)}
    if recent:
        stats["last_independent"]=recent
    if pending:
        stats["difficulty_on"]=last["occurred_on"]
        if last["id"]!=representative["id"] and last["gap"]:
            stats.update(prior_gap=last["gap"][:96],evidence_id=last["id"])
        reason="近期卡点待复查" if last["occurred_on"]==representative["occurred_on"] else "之前的卡点仍需独立验证"
    elif stale:
        reason="最近一次独立完成已超过 90 天"
    elif len(days)>=2:
        reason="已有不同日期的独立完成记录"
    elif representative["stage"]=="看过答案":
        reason="看过答案，尚无独立完成证据"
    else:
        reason="独立作答证据有限"
    if representative["review"]=="keep":
        reason="长期保留 · "+reason
    return representative,stats,reason


def annotate(entries,today):
    """The owner can inspect every row and reverse all exclusions."""
    groups=defaultdict(list)
    for r in entries:
        group=r.pop("group_id",None)
        if r["kind"]=="attempt":
            r["archive_reason"]=excluded(r,today)
            if not r["archive_reason"]:
                groups[group].append(r)
    for rows in groups.values():
        head,stats,reason=summarize(rows,today)
        head.update(practice=stats,selection_reason=reason)
        for r in rows:
            if r is not head:
                r["archive_reason"]="同类已有代表题"


def filters(data):
    if data is None:
        return {}
    if not isinstance(data,dict) or data.keys()-set(FACETS):
        raise Problem(400,"只支持知识点、考察能力、使用方法和同型题筛选")
    return {k:normalized(string(data,k,120)) for k in data}


def histories(db,task,today,groups=None):
    args=[task,task,today.isoformat(),cutoff(today)]
    where=""
    if groups is not None:
        if not groups:
            return
        where=" AND g.group_id IN ("+",".join("?" for _ in groups)+")"
        args.extend(groups)
    # No textbook bodies or full attempts are needed to evaluate the practice history.
    by_group=defaultdict(list)
    for row in db.execute("""SELECT g.group_id,e.id,e.stage,e.review,e.occurred_on,e.updated_at,
            substr(e.gap,1,96) AS gap FROM project_groups g JOIN project_entries e ON e.id=g.id
            WHERE g.task_id=? AND e.task_id=? AND e.kind='attempt' AND e.occurred_on<=?
            AND (e.review='keep' OR (e.review='normal' AND e.occurred_on>=?))"""+where,args):
        by_group[row["group_id"]].append(row)
    for rows in by_group.values():
        yield summarize(rows,today)


def fetch_attempt(db,task,ident):
    r=db.execute("""SELECT id,title,body,approach,gap,stage,occurred_on,knowledge,ability,method,family
                    FROM project_entries WHERE id=? AND task_id=? AND kind='attempt'""",(ident,task)).fetchone()
    return dict(r)


def latest(db,task,today):
    picked=max(histories(db,task,today),
               key=lambda hit:(hit[0]["occurred_on"],hit[0]["updated_at"],hit[0]["id"]),default=None)
    if not picked:
        return []
    head,stats,reason=picked
    return [dict(fetch_attempt(db,task,head["id"]),practice=stats,selection_reason=reason)]


def search(db,task,today,query,match,facets):
    args=dict(task=task,today=today.isoformat(),old=cutoff(today),match=match)
    conditions=""
    if facets:
        db.create_function("task_label",1,normalized,deterministic=True)
        for field,value in facets.items():  # validated field names from filters()
            conditions+=f" AND task_label(e.{field})=:filter_{field}"
            args["filter_"+field]=value
    # Exclude private/old/retired candidates before allocating the search budget.
    source="""FROM project_search f JOIN project_entries e ON e.id=f.entry
            JOIN project_groups g ON g.id=e.id AND g.task_id=e.task_id
            WHERE project_search MATCH :match AND e.task_id=:task AND e.kind='attempt'
            AND e.occurred_on<=:today AND (e.review='keep' OR (e.review='normal' AND e.occurred_on>=:old))
            """+conditions
    rank="bm25(project_search,0,0,0,4,1) AS distance"
    fields="""SELECT g.group_id,e.id,e.title,e.knowledge,e.ability,e.method,e.family,e.gap,
                     e.approach,f.part,f.excerpt,"""+rank+" "
    hits=db.execute(fields+source+" ORDER BY distance,e.occurred_on DESC,f.rowid LIMIT 160",args).fetchall()
    summaries=None
    if len(hits)==160:
        # Repeated views and long attempts can exhaust a chunk-based limit. Rank distinct
        # families first, then fetch matching chunks only for their representatives.
        groups=[r[0] for r in db.execute(
            "WITH candidates AS MATERIALIZED (SELECT g.group_id,e.occurred_on,"+rank+" "+source+") "
            "SELECT group_id FROM candidates GROUP BY group_id "
            "ORDER BY min(distance),max(occurred_on) DESC,group_id LIMIT 160",args)]
        summaries=list(histories(db,task,today,groups))
        ids={f"id{i}":head["id"] for i,(head,_,_) in enumerate(summaries)}
        if not ids:
            return []
        selected=" AND e.id IN ("+",".join(":"+key for key in ids)+")"
        hits=db.execute(fields+source+selected+" ORDER BY f.rowid",{**args,**ids})
    keys=index.terms(query)
    raw=query.casefold()
    def strength(text):
        overlap=len(index.terms(text) & keys)
        return (2 if raw in text.casefold() else 1 if overlap>=min(2,len(keys)) else 0,overlap)
    best={}
    groups=set()
    for hit in hits:
        labels=[hit[k] for k in FACETS]
        text=" ".join([hit["title"],hit["excerpt"],hit["approach"],hit["gap"],*labels])
        level,overlap=strength(text)
        if not level:
            continue
        exact_field=any(normalized(v).casefold()==raw for v in labels)
        grade=(3 if exact_field else level,overlap,-hit["distance"])
        ident=hit["id"]
        if ident not in best or grade>best[ident][0]:
            best[ident]=(grade,hit)
            groups.add(hit["group_id"])
    ranked=[]
    if summaries is None:
        summaries=histories(db,task,today,groups)
    for head,stats,reason in summaries:
        ident=head["id"]
        item=best.get(ident)
        # An archived example may point to an unresolved gap, but its full text stays out.
        if not item and stats.get("prior_gap"):
            level,n=strength(stats["prior_gap"])
            if level:
                item=((level,n,0),None)
        if item is None:
            continue
        (level,n,relevance),hit=item
        score=(level,n,head["occurred_on"]>=cutoff(today),"difficulty_on" in stats,relevance,
               head["occurred_on"],head["updated_at"],ident)
        ranked.append((score,head,stats,reason,hit))
    selected=[]
    for _,head,stats,reason,hit in sorted(ranked,reverse=True)[:2]:
        if hit is None:
            row=fetch_attempt(db,task,head["id"])
            row["excerpt"]=row.pop("body")[:240]
            row["part"]="1.1"
        else:
            row={k:v for k,v in dict(hit).items() if k not in ("group_id","distance")}
            row.update(stage=head["stage"],occurred_on=head["occurred_on"])
        selected.append(dict(row,practice=stats,selection_reason=reason))
    return selected
