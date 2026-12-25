"""Pick representative attempts without treating attempts as proof of lasting mastery."""
from collections import defaultdict
from datetime import date
from hashlib import sha256
import json
from . import index, task_labels
from .task_labels import FACETS, normalized
from .store import Problem, string

DIFFICULTY = {"提示后完成", "仍有疑问"}
INACTIVE = {"archive":"手动归档", "resolved":"已解决"}


def initialize(db):
    # Derived local index only. Restores and old preview databases rebuild it from source.
    db.execute("""CREATE TABLE IF NOT EXISTS project_groups(
                  id TEXT PRIMARY KEY, task_id TEXT NOT NULL, group_id TEXT NOT NULL)""")
    # Preview 2 writes project_groups positionally. Keep its three-column layout.
    db.execute("""CREATE TABLE IF NOT EXISTS project_label_keys(
                  id TEXT PRIMARY KEY,task_id TEXT NOT NULL,knowledge TEXT NOT NULL,
                  ability TEXT NOT NULL,method TEXT NOT NULL,family TEXT NOT NULL)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS remove_label_keys AFTER DELETE ON project_entries
                  BEGIN DELETE FROM project_label_keys WHERE id=OLD.id; END""")
    for name in FACETS:
        db.execute(f"CREATE INDEX IF NOT EXISTS by_label_{name} ON project_label_keys(task_id,{name},id)")
    db.execute("CREATE TABLE IF NOT EXISTS project_label_revision(signature TEXT PRIMARY KEY)")
    signature=sha256(json.dumps(task_labels.DEFAULTS,sort_keys=True).encode()).hexdigest()
    if not db.execute("SELECT 1 FROM project_label_revision WHERE signature=?",(signature,)).fetchone():
        db.execute("DELETE FROM project_label_keys")
        db.execute("DELETE FROM project_label_revision")
        db.execute("INSERT INTO project_label_revision VALUES (?)",(signature,))
    db.execute("CREATE INDEX IF NOT EXISTS by_family ON project_groups(task_id,group_id,id)")
    db.execute("""CREATE TRIGGER IF NOT EXISTS remove_group AFTER DELETE ON project_entries
                  BEGIN DELETE FROM project_groups WHERE id=OLD.id; END""")
    missing=db.execute("""SELECT DISTINCT e.task_id FROM project_entries e
            LEFT JOIN project_groups g ON g.id=e.id LEFT JOIN project_label_keys k ON k.id=e.id
            WHERE e.kind='attempt' AND (g.id IS NULL OR k.id IS NULL)""").fetchall()
    for row in missing:
        rebuild(db,row["task_id"])


def rebuild(db,task):
    mapping=task_labels.load(db,task)
    for row in db.execute("""SELECT id,task_id,title,body,knowledge,ability,method,family
                          FROM project_entries WHERE task_id=? AND kind='attempt'""",(task,)):
        project(db,row,mapping)


def project(db,row,mapping=None):
    # Without an explicit family, the same title alone is never a reason to hide a problem.
    mapping=mapping or task_labels.load(db,row["task_id"])
    labels=[task_labels.resolve(mapping,key,row[key]) for key in FACETS]
    identity=labels.copy()
    if not row["family"]:
        identity.extend((row["title"], row["body"]))
    group=sha256(json.dumps(identity,ensure_ascii=False).encode("utf8")).hexdigest()
    db.execute("INSERT OR REPLACE INTO project_groups VALUES (?,?,?)",(row["id"],row["task_id"],group))
    db.execute("INSERT OR REPLACE INTO project_label_keys VALUES (?,?,?,?,?,?)",
               (row["id"],row["task_id"],*labels))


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


def changes(db,task,today,query="",attempts=(),facets=None):
    """Recent evidence in a single topic and ability. Never infer a permanent skill."""
    mapping=task_labels.load(db,task)
    related={(task_labels.resolve(mapping,"ability",r.get("ability","")),
              task_labels.resolve(mapping,"knowledge",r.get("knowledge",""))) for r in attempts}
    grouped=defaultdict(list)
    args=dict(task=task,today=today.isoformat(),old=cutoff(today))
    source="project_label_keys k"
    where="k.task_id=:task AND "
    if query:
        # Limit history lookup to exact cue labels and the matching attempt groups.
        # Use the two existing label indexes rather than reading every skill in a large task.
        args.update(skill=task_labels.resolve(mapping,"ability",query),
                    topic=task_labels.resolve(mapping,"knowledge",query))
        lookups=["SELECT id FROM project_label_keys WHERE task_id=:task AND ability=:skill",
                 "SELECT id FROM project_label_keys WHERE task_id=:task AND knowledge=:topic"]
        for i,(skill,topic) in enumerate(sorted(related)):
            if not skill or skill==args["skill"] or topic==args["topic"]:
                continue
            args[f"s{i}"],args[f"t{i}"]=skill,topic
            lookups.append(f"SELECT id FROM project_label_keys WHERE task_id=:task AND ability=:s{i} AND knowledge=:t{i}")
        source="("+" UNION ".join(lookups)+") matches CROSS JOIN project_label_keys k ON k.id=matches.id"
        where=""
    for r in db.execute(f"""SELECT e.id,e.ability,e.knowledge,e.stage,e.gap,e.occurred_on,
                           k.ability AS skill,k.knowledge AS topic
        FROM {source} CROSS JOIN project_entries e ON e.id=k.id
        WHERE {where}k.ability!='' AND e.occurred_on<=:today
          AND (e.review='keep' OR (e.review='normal' AND e.occurred_on>=:old))
        ORDER BY e.occurred_on DESC,e.updated_at DESC,e.id""",args):
        key=r["skill"],r["topic"]
        if facets and any(facets.get(k) and task_labels.resolve(mapping,k,facets[k])!=r[col]
                          for k,col in (("ability","skill"),("knowledge","topic"))):
            continue
        grouped[key].append(r)
    out=[]
    for rows in grouped.values():
        last=next((r for r in rows if r["stage"] in DIFFICULTY or r["gap"]),None)
        if not last:
            continue
        wins=[r for r in rows if r["stage"]=="独立完成" and r["occurred_on"]>last["occurred_on"]]
        days=len({r["occurred_on"] for r in wins})
        state="卡点待复查" if not days else "已独立完成一次" if days==1 else "多日独立完成"
        if wins and (today-date.fromisoformat(wins[0]["occurred_on"])).days>90:
            state="独立记录已超过 90 天"
        item=dict(ability=last["ability"],knowledge=last["knowledge"],difficulty_on=last["occurred_on"],
                  evidence_id=last["id"],gap=last["gap"][:80],independent_days=days,state=state)
        if wins:
            item.update(last_independent=wins[0]["occurred_on"],latest_id=wins[0]["id"])
        out.append(item)
    out.sort(key=lambda item:item.get("last_independent",item["difficulty_on"]),reverse=True)
    return out[:2 if query else 3]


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
    r=db.execute("""SELECT id,version,title,body,approach,gap,stage,occurred_on,knowledge,ability,method,family
                    FROM project_entries WHERE id=? AND task_id=? AND kind='attempt'""",(ident,task)).fetchone()
    return dict(r)


def latest(db,task,today):
    picked=max(histories(db,task,today),
               key=lambda hit:(hit[0]["occurred_on"],hit[0]["updated_at"],hit[0]["id"]),default=None)
    if not picked:
        return []
    head,stats,reason=picked
    return [dict(fetch_attempt(db,task,head["id"]),practice=stats,selection_reason=reason)]


def suggestions(db,task,today,field,hint="",knowledge=""):
    """A short list of reusable names, never example text or private rule lists."""
    if field not in FACETS or any(not isinstance(v,str) or len(v)>120 for v in (hint,knowledge)):
        raise Problem(400,"请选择标签类型，线索最多 120 字")
    mapping=task_labels.load(db,task)
    args=dict(task=task,today=today.isoformat(),old=cutoff(today),
              hint=normalized(hint),key=task_labels.resolve(mapping,field,hint),
              knowledge=task_labels.resolve(mapping,"knowledge",knowledge))
    return [r[0] for r in db.execute(f"""
        SELECT k.{field} FROM project_groups g JOIN project_entries e ON e.id=g.id AND e.task_id=g.task_id
        JOIN project_label_keys k ON k.id=e.id AND k.task_id=e.task_id
        WHERE g.task_id=:task AND e.kind='attempt' AND e.occurred_on<=:today
        AND (e.review='keep' OR (e.review='normal' AND e.occurred_on>=:old))
        AND k.{field}!='' AND (:knowledge='' OR k.knowledge=:knowledge)
        AND (:hint='' OR k.{field}=:key OR instr(k.{field},:hint)>0 OR instr(e.{field},:hint)>0)
        GROUP BY k.{field} ORDER BY k.{field}=:key DESC,count(DISTINCT g.group_id) DESC,
        max(e.occurred_on) DESC,k.{field} LIMIT 6""",args)]


def method_examples(db,task,today,labels,knowledge=""):
    """One intact, short approach per suggested method. Do not send bodies or long fragments."""
    if not labels:
        return []
    key=task_labels.resolve(task_labels.load(db,task),"knowledge",knowledge)
    params=[task,today.isoformat(),cutoff(today),key,key,*labels]
    slots=",".join("?" for _ in labels)
    rows=db.execute(f"""
        WITH ranked AS (
            SELECT k.method,e.approach,row_number() OVER (
                PARTITION BY k.method ORDER BY e.occurred_on DESC,e.updated_at DESC,e.id) AS n
            FROM project_label_keys k JOIN project_entries e ON e.id=k.id AND k.task_id=e.task_id
            WHERE k.task_id=? AND e.kind='attempt' AND e.occurred_on<=?
            AND (e.review='keep' OR (e.review='normal' AND e.occurred_on>=?))
            AND (?='' OR k.knowledge=?) AND k.method IN ({slots})
            AND e.stage!='看过答案' AND length(e.approach) BETWEEN 1 AND 48)
        SELECT method,approach FROM ranked WHERE n=1""",params)
    found=dict(rows)
    return [[label,found[label]] for label in labels if label in found]


def search(db,task,today,query,match,facets):
    args=dict(task=task,today=today.isoformat(),old=cutoff(today),match=match)
    conditions=""
    mapping=task_labels.load(db,task)
    for field,value in facets.items():  # validated field names from filters()
        conditions+=f" AND k.{field}=:filter_{field}"
        args["filter_"+field]=task_labels.resolve(mapping,field,value)
    selected=by_label(db,task,today,query,mapping,conditions,args)
    if selected or not match:
        return selected
    return by_text(db,task,today,query,conditions,args)


def by_label(db,task,today,query,mapping,conditions,args):
    # Full-label matches have their own indexes, independent of the spelling or
    # tokenizer. Apply permissions, visibility and all filters before limiting.
    lookups=[]
    for field in FACETS:
        args[field]=task_labels.resolve(mapping,field,query)
        lookups.append(f"SELECT id FROM project_label_keys WHERE task_id=:task AND {field}=:{field}")
    eligible=""" FROM project_entries e JOIN project_groups g ON g.id=e.id AND g.task_id=e.task_id
            JOIN project_label_keys k ON k.id=e.id AND k.task_id=e.task_id
            WHERE e.task_id=:task AND e.kind='attempt' AND e.occurred_on<=:today
            AND (e.review='keep' OR (e.review='normal' AND e.occurred_on>=:old))"""
    groups=[r[0] for r in db.execute("SELECT g.group_id"+eligible+conditions+
        " AND e.id IN ("+" UNION ".join(lookups)+") GROUP BY g.group_id "
        "ORDER BY max(e.occurred_on) DESC,g.group_id LIMIT 160",args)]
    if groups:
        def priority(item):
            head,stats,_=item
            return (head["occurred_on"]>=args["old"],"difficulty_on" in stats,
                    head["occurred_on"],head["updated_at"],head["id"])
        selected=[]
        for head,stats,reason in sorted(histories(db,task,today,groups),key=priority,reverse=True)[:2]:
            row=fetch_attempt(db,task,head["id"])
            row["excerpt"]=row.pop("body").split("\f",1)[0][:800]
            row["part"]="1.1"
            matches=[k for k in FACETS if row[k] and task_labels.resolve(mapping,k,row[k])==args[k]]
            if not any(normalized(row[k])==normalized(query) for k in matches):
                row["matched_alias"]=query[:120]
                reason="同义标签命中 · "+reason
            selected.append(dict(row,practice=stats,selection_reason=reason))
        return selected
    return []


def by_text(db,task,today,query,conditions,args):
    # Exclude private/old/retired candidates before allocating the search budget.
    source="""FROM project_search f JOIN project_entries e ON e.id=f.entry
            JOIN project_groups g ON g.id=e.id AND g.task_id=e.task_id
            JOIN project_label_keys k ON k.id=e.id AND k.task_id=e.task_id
            WHERE project_search MATCH :match AND e.task_id=:task AND e.kind='attempt'
            AND e.occurred_on<=:today AND (e.review='keep' OR (e.review='normal' AND e.occurred_on>=:old))
            """+conditions
    rank="bm25(project_search,0,0,0,4,1) AS distance"
    fields="""SELECT g.group_id,e.id,e.version,e.title,e.knowledge,e.ability,e.method,e.family,e.gap,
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
    literal=task_labels.needs_literal(query)
    def strength(text):
        overlap=len(index.terms(text) & keys)
        partial=not literal and overlap>=min(2,len(keys))
        return (2 if raw in text.casefold() else int(partial),overlap)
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
