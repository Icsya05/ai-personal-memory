"""One-hop candidate relations for explanation. Edges have no user or mastery semantics."""
from collections import defaultdict
from datetime import timedelta
import re

from . import context,index,practice,task_labels
from .store import Problem

# Starter vocabulary, not a syllabus. Use explicit per-question cues for other routes.
RELATIONS={
    "泰勒公式":("高阶导数","阶乘","函数极限"),
    "泰勒展开":("高阶导数","阶乘","函数极限"),
    "复合函数求导":("基本导数公式","复合函数"),
    "分部积分法":("乘积求导","不定积分"),
    "函数单调性":("函数定义域","不等式"),
    "二次函数最值":("配方法","区间"),
    "斜面动力学":("受力分析","正交分解","牛顿第二定律"),
    "平抛运动":("匀速直线运动","自由落体运动","运动的合成与分解"),
    "电功率":("欧姆定律","电功"),
    "化学计量计算":("化学方程式配平","物质的量","摩尔质量"),
    "溶液稀释":("物质的量浓度","体积单位换算"),
    "定语从句":("句子成分","先行词"),
    "被动语态":("过去分词","时态","句子成分"),
    "二分查找":("数组下标","循环条件","有序性"),
    "归并排序":("递归","有序数组合并"),
    "广度优先搜索":("队列","图的存储"),
    "等高线判读":("比例尺","相对高度"),
    "条件概率":("样本空间","交集"),
    "贝叶斯公式":("条件概率","全概率公式"),
    "需求价格弹性":("百分比变化","比值"),
    "资产负债表":("借贷记账法","会计恒等式"),
    "透视绘画":("视平线","消失点"),
}


def labels(mapping,target,explicit):
    canonical=lambda name:task_labels.resolve(mapping,"knowledge",name)
    target=canonical(target)
    if explicit is not None:
        if not isinstance(explicit,list) or len(explicit)>3 or any(
                not isinstance(v,str) or len(v)>120 or not v.strip() for v in explicit):
            raise Problem(400,"前置知识最多三个完整标签，每个 1 至 120 字")
        candidates=explicit
    else:
        routes={v for k,v in RELATIONS.items() if canonical(k)==target}
        if len(routes)!=1:
            return []
        candidates=routes.pop()
    return list(dict.fromkeys(canonical(v) for v in candidates if canonical(v)!=target))


def evidence(db,client,task,mapping,label,today):
    # Keep the working set small. Only dated attempts count, never a textbook or an inferred skill.
    start=(today-timedelta(days=90)).isoformat()
    end=today.isoformat()
    for r in db.execute("""SELECT e.id,e.occurred_on,e.stage,k.ability,e.ability AS stored_ability,substr(e.gap,1,64) AS gap
            FROM project_label_keys k CROSS JOIN project_entries e ON k.id=e.id AND e.task_id=k.task_id
            WHERE k.task_id=? AND k.knowledge=? AND e.kind='attempt'
            AND e.review IN ('normal','keep') AND e.occurred_on BETWEEN ? AND ?
            AND e.stage!='看过答案' AND (e.gap!='' OR e.stage IN ('独立完成','提示后完成','仍有疑问'))
            ORDER BY e.occurred_on DESC,e.updated_at DESC,e.id LIMIT 64""",(task,label,start,end)):
        yield dict(r,source="task")

    names=[label]+[n for n,v in mapping["knowledge"].items() if v==label and n!=label]
    where,args=index.scope(client,end,None)
    # Resolve only exact, approved spellings. An unscoped or hidden exercise must not affect the counts.
    ids=set()
    for name in names:
        hit=db.execute("""SELECT topic_id FROM memory_topic_names
            WHERE user_id=? AND name_key=? AND name=?""",(client["user"],name.casefold(),name)).fetchone()
        if hit:
            ids.add(hit[0])
    if not ids:
        return
    args["start"]=start
    bound=index.listed_values(args,"topic",sorted(ids))
    for r in db.execute(f"""SELECT m.id,m.occurred_on,substr(m.text,1,12) AS prefix
        FROM memories m WHERE m.topic_id IN ({bound}) AND m.kind='exercise' AND {where}
        AND m.occurred_on>=:start
        ORDER BY m.occurred_on DESC,m.rowid DESC LIMIT 64""",args):
        stage=context.STAGE.match(r["prefix"])
        if stage and (stage[1] in practice.DIFFICULTY or stage[1]=="独立完成"):
            yield dict(id=r["id"],occurred_on=r["occurred_on"],stage=stage[1],gap="",ability="",source="ordinary")


def difficulty(row):
    return bool(row.get("gap") or row["stage"] in practice.DIFFICULTY)


def rank(r):
    concern=difficulty(r)
    return (concern,not r["independent_days"] if concern else r["independent_days"]>=2,
            r["occurred_on"],r["source"]=="task")


def summaries(label,rows):
    # E.g. fast arithmetic in a topic should not clear a separate modelling gap.
    groups=defaultdict(list)
    for row in rows:
        ability=row["ability"]
        stored=task_labels.normalized(row.get("stored_ability",ability))
        # A conflicting alias must not contribute dates to a different condition.
        separate=stored if mode(stored)!=mode(ability) else None
        groups[ability,separate].append(row)
    return [timeline(label,records) for records in groups.values()]


# Whole labels only. A bare label does not tell us whether the attempt was timed.
_MODE=re.compile(r"(不限时|限时)?\s*(口述|口试|口头作答|书面作答|笔试)")


def mode(label):
    match=_MODE.fullmatch(task_labels.normalized(label))
    if match:
        timing,name=match.groups()
        return ("oral" if name in ("口述","口试","口头作答") else "written",timing)
    return None


def condition_peer(first,group):
    """Only eligible work under a distinct explicit mode can use the spare slot."""
    original=mode(first.get("ability",""))
    if not difficulty(first) or not original or original!=mode(first.get("stored_ability","")):
        return None
    candidates=[]
    for row in group:
        current=mode(row.get("ability",""))
        if (not current or current!=mode(row.get("stored_ability","")) or current[0]==original[0]
                or row["id"]==first["id"] or row["occurred_on"]<=first["occurred_on"]
                or row["stage"]!="独立完成" or difficulty(row)):
            continue
        candidates.append(row)
    candidates.sort(key=lambda r:r["id"])
    return max(candidates,key=lambda r:(r["occurred_on"],r["source"]=="task"),default=None)


def timeline(label,rows):
    """A later independent day is counterevidence, never proof the earlier issue is gone."""
    order=lambda r:(r["occurred_on"],r["source"]=="task",bool(r["gap"]))
    problem=max((r for r in rows if difficulty(r)),key=order,default=None)
    wins=[r for r in rows if r["stage"]=="独立完成" and not r["gap"] and
          (not problem or r["occurred_on"]>problem["occurred_on"])]
    days={r["occurred_on"] for r in wins}
    # Two different later days retire the old concern. Never describe a single win as mastery.
    latest=max(wins,key=order,default=None)
    row=problem if problem and len(days)<2 else latest
    item=dict(knowledge=label,id=row["id"],source=row["source"],occurred_on=row["occurred_on"],
              stage=row["stage"],independent_days=len(days))
    if row["ability"]:
        item["ability"]=row["ability"]
        item["stored_ability"]=row.get("stored_ability","")
    if row["gap"]:
        item["gap"]=row["gap"]
    if row is problem and latest:
        item["last_independent"]=latest["occurred_on"]
    return item


def describe(row,compact=False):
    """Preserve uncertainty and time order, including contrary evidence, in one short observation."""
    days=row["independent_days"]
    if difficulty(row):
        observation="当时"+row["stage"]
        if gap:=row.get("gap"):
            cap=12 if compact else 46
            observation+="，卡在「"+gap[:cap]+("…" if len(gap)>cap else "")+"」"
        if days:
            observation+="。同组此后有 1 天独立完成，最近 "+row["last_independent"]
        elif not compact:
            observation+="。同组近 90 天可见记录中，此后未见跨日独立完成"
    else:
        observation="当时独立完成" if compact else f"近 90 天内有 {days} 天独立完成的记录"
    knowledge=row["knowledge"] if not compact else row["knowledge"][:38]
    item=dict(knowledge=knowledge,observation=observation,occurred_on=row["occurred_on"],
              source=row["source"],id=row["id"])
    ability=row.get("ability")
    if ability:
        stored=task_labels.normalized(row.get("stored_ability",""))
        if stored and (mode(stored) or mode(ability)):
            ability=stored
        item["ability"]=ability[:36]
    return item


def collect(db,client,task,target,explicit,today,result):
    mapping=task_labels.load(db,task)
    names=labels(mapping,target,explicit)
    if not names:
        return
    def base(row):
        return task_labels.resolve(mapping,"knowledge",row.get("knowledge","")) in names
    # A substring match in the main search must not turn a foundation into a current-topic failure.
    result["attempts"]=[r for r in result["attempts"] if not base(r)]
    result["ability_changes"]=[r for r in result["ability_changes"] if not base(r)]
    groups={name:summaries(name,evidence(db,client,task,mapping,name,today)) for name in names}
    options=[max(group,key=rank) for group in groups.values() if group]
    selected=sorted(options,key=rank,reverse=True)[:2]
    if selected and (len(selected)==1 or not difficulty(selected[1])):
        first=selected[0]
        peer=condition_peer(first,groups[first["knowledge"]])
        if peer:
            selected=[first,dict(peer,condition_peer=True)]
    result["prerequisites"]=selected
