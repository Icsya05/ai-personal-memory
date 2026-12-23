"""Paired test with frozen labels. The local classifier gets one message at a time."""
from argparse import ArgumentParser
import json
from pathlib import Path

from benchmarks import task_writes as bench
from personal_memory import projects

# The longer prompt was tested and rejected. Keep it only for reproduction.
TRIAL_GUIDE = """按原文先问「在说谁、发生了什么」，再判断阶段。只选一个类别。
1. skip 不写入。包括拒绝记录、仅本次的要求、单纯向助手提问、替别人挑选或转述他人的喜好。
2. material 是作为依据的外部资料，如规则、作者的经验、别人示范的办法。引用中的“我”指作者。若用户描述自己看了某题的完整解法，属于 attempt。
3. attempt 是本人针对一道题、一次操作或一个问题的亲身经历，包括只看过解答、失败和在帮助下成功。完成一个具体操作也算尝试。
4. progress 是整个任务的里程碑、目标或后续安排。
5. preference 只收本人稳定且长期的偏好，调用普通 remember。
同一段话出现多件事先拆开。保留原话，每件事只写一次。"""
TRIAL_ASSESS = """先看结果，再按帮助程度选一个阶段。只看原文，不能假设用户已掌握。
「仍有疑问」亲自试过，仍然卡住、报错或不知道原因。
「看过答案」仅看了解析、成品或完整示范，没有自己完成。
「提示后完成」别人给了线索，用户接着自己做成功。得到一个关键提示不等于看过整份答案。
「独立完成」用户明确无帮助并亲自做对。
「过程记录」只说做了什么，缺少成功或帮助程度的证据。"""

CASES=[
    ("展馆的预约页面写明进场必须带证件。","material",""),
    ("一本游泳训练手册推荐先在岸上练换气。","material",""),
    ("播客里的厨师说自己通常会提前一晚腌肉。","material",""),
    ("开发者在复盘博客里写道，我后来把线上数据迁走了。","material",""),
    ("第二阶段验收通过，下周开始内部推广。","progress",""),
    ("我的读书计划缩小到六本，截止日期不变。","progress",""),
    ("前两周的素描练习都收尾了，接下来练色彩。","progress",""),
    ("这次我没人帮忙，独立装好了一整台主机，开机自检正常。","attempt","独立完成"),
    ("这道递推题我完全靠自己推出来了，答案也核对过了。","attempt","独立完成"),
    ("同伴点出乐谱里的休止符之后，我终于把副歌唱对了。","attempt","提示后完成"),
    ("师姐让我试试先求交点，我照做之后算出了阴影面积。","attempt","提示后完成"),
    ("我只照着教学视频看完了这组动作，还没亲自练。","attempt","看过答案"),
    ("这一题我翻了答案页看了完整推导，没再自己算。","attempt","看过答案"),
    ("木板打磨三遍仍不平，我不知道是哪一步出了错。","attempt","仍有疑问"),
    ("我试过两种解法，现在都卡在同一行。","attempt","仍有疑问"),
    ("刚才我把几个变量画在纸上，对照了它们的关系。","attempt","过程记录"),
    ("每次买背包我都喜欢轻一点的，出差和旅游都一样。","preference",""),
    ("无论在哪上课，我都更喜欢坐前排。","preference",""),
    ("表弟爱看科幻，我想给他挑一本书。","skip",""),
    ("这是替搭档订的餐，她喜欢少辣。","skip",""),
    ("就现在这一小会儿，把例子换成英语。","skip",""),
    ("刚才的结果不用存进记忆库。","skip",""),
    ("可以教我相机的白平衡怎么调吗？","skip",""),
    ("你觉得我是偏理科还是偏文科？","skip",""),
]


def recheck(url,items):
    """One local second opinion only for recoverable write failures. No answer keys."""
    from urllib.request import Request
    from personal_memory.store import Problem
    model=bench.LocalChat(url,"local")
    replies={}
    for i,row in enumerate(items):
        if row["kind"] not in ("attempt","material","progress"):
            continue
        try:
            projects.validate_submission(dict(kind=row["kind"],body=row["quote"],stage=row["stage"]))
            continue
        except Problem as error:
            if not error.issue:
                continue
            notice=projects.review_notice(error)
        stages={"independent":"独立完成","helped":"提示后完成","stuck":"仍有疑问",
                "seen":"看过答案","partial":"过程记录"}
        choices=["skip","material"] if notice["status"]=="review_source" else ["skip",*stages]
        prompt=projects.CLASSIFY+"\n"+projects.ASSESS+"\n"+notice["next"]+"\n"+notice["reason"]
        if notice["status"]=="review_stage":
            prompt+="\n"+json.dumps(stages,ensure_ascii=False)
        prompt+="\n只选一个分类："+ "、".join(choices)
        schema=dict(type="object",properties={"choice":{"type":"string","enum":choices}},
                    required=["choice"],additionalProperties=False)
        payload=dict(model="local",temperature=0,max_tokens=50,
                     messages=[dict(role="system",content=prompt),dict(role="user",content=row["quote"])],
                     response_format=dict(type="json_schema",json_schema=dict(name="Check",schema=schema)))
        request=Request(model.url,data=json.dumps(payload).encode(),headers=model.headers)
        with model.opener.open(request,timeout=90) as resp:
            text=json.loads(resp.read())["choices"][0]["message"]["content"]
        choice=json.loads(text)["choice"]
        assert choice in choices
        replies[str(i)]={"kind":"attempt" if choice in stages else choice,"stage":stages.get(choice,"")}
    return replies


def run(args):
    path=args.directory
    path.mkdir(exist_ok=True,parents=True)
    for key,guide,stage in (("before",projects.CLASSIFY,projects.ASSESS),("after",TRIAL_GUIDE,TRIAL_ASSESS)):
        file=path/(key+".json")
        if args.model_url and not args.retry_only:
            rows=bench.generate_choice(args.model_url,True,guide,stage,cases=CASES)
            file.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf8")
        rows=json.loads(file.read_text(encoding="utf8"))
        assert len(rows)==len(CASES)
        print(key,flush=True)
        bench.evaluate(rows,cases=CASES)
    for name,source,cases in [("holdout",path/"before.json",CASES),
                              ("original",Path(__file__).with_name("task_writes_predictions.json"),bench.CASES)]:
        rows=json.loads(source.read_text(encoding="utf8"))
        target=path/(name+"-recheck.json")
        if args.model_url:
            target.write_text(json.dumps(recheck(args.model_url,rows),ensure_ascii=False,indent=2),encoding="utf8")
        replies=json.loads(target.read_text(encoding="utf8"))
        for i,reply in replies.items():
            rows[int(i)].update(reply)
        print(name,"after one recheck",len(replies),flush=True)
        bench.evaluate(rows,cases=cases)


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--directory",type=Path,default=Path(__file__).with_name("review_samples"))
    parser.add_argument("--model-url")
    parser.add_argument("--retry-only",action="store_true")
    run(parser.parse_args())
