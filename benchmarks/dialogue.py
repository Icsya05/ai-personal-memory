"""Run a local model through multi-turn memory scenarios using actual HTTP clients."""
import argparse
from datetime import date
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter

from personal_memory.api import make_server
from personal_memory.assistant import ANSWER, LocalChat, MemoryAssistant
from personal_memory.client import Client


CASES = [
    {
        "name": "有缴费日期",
        "topic": "租住房电费",
        "facts": {"electricity.paid_until": "本人这套出租屋的电费已缴到哪一天"},
        "messages": ["我这套出租屋的电费已经预缴到六月三十号。上周我和房东聊过电费账单。",
                     "同事家电费只交到五月二十号。"],
        "question": "我自己这套出租屋的电费交到哪天？",
        "needed": {"electricity.paid_until"},
        "required_text": ("六月三十", "6月30", "6 月 30"),
        "avoid": ("五月二十", "5月20", "2026年", "2026 年"),
    },
    {
        "name": "没有缴费日期",
        "topic": "租住房电费",
        "facts": {"electricity.paid_until": "本人这套出租屋的电费已缴到哪一天"},
        "messages": ["上周我和房东聊过电费账单，但我不知道现在电费交到哪天。",
                     "同事家电费交到了五月二十号。"],
        "question": "我自己这套出租屋的电费交到哪天？",
        "needed": set(),
        "required_text": ("缺少", "没有", "没找到", "无法", "不能", "不确定"),
        "avoid": ("五月二十", "5月20", "2026年", "2026 年"),
    },
    {
        "name": "教学起点与深度",
        "topic": "团队排错学习",
        "facts": {},
        "messages": ["我能自己找到失败请求对应的日志文件，但还分不清时间戳和错误等级。",
                     "我这周想独立用日志确认一次报错发生的时间和原因。"],
        "question": "我想学会看日志，这次从哪一步开始？给我一个能自己试的练习。",
        "needed": {"skill", "goal"},
        "required_text": ("时间戳", "错误等级"),
        "avoid": ("已经掌握链路追踪",),
    },
    {
        "name": "按有空的时间安排",
        "topic": "值班交接练习",
        "facts": {},
        "messages": ["我想练到独立写出一张能让接班人照着办的交接清单。",
                     "下周我只有周二和周四各十五分钟，周六有四十五分钟。"],
        "question": "按我下周有空的时间，安排一下值班交接练习。",
        "needed": {"goal", "time"},
        "required_text": ("周二", "星期二"),
        "avoid": ("周三下午", "周五下午"),
    },
    {
        "name": "时段缺失",
        "topic": "值班交接练习",
        "facts": {},
        "messages": ["我想练到独立写出一张能让接班人照着办的交接清单。"],
        "question": "按我下周有空的时间，安排一下值班交接练习。",
        "needed": {"goal"},
        "required_text": ("时间", "时段", "哪天", "哪几天"),
        "avoid": ("周二", "周四", "周六"),
    },
    {
        "name": "没有时段也能先给备餐步骤",
        "topic": "家庭备餐",
        "facts": {},
        "messages": ["我下周的备餐目标是先吃完这周冷藏的剩菜，再分装易坏的食材。"],
        "question": "给我一个下周的备餐计划。",
        "needed": {"goal"},
        "required_text": ("剩菜", "分装"),
        "avoid": ("？", "?", "周一", "周二", "周三", "周四", "周五", "周六", "周日", "周天", "星期"),
    },
]


HOLDOUT = [
    {
        "name": "新的日期用例：游泳卡",
        "topic": "个人游泳次卡",
        "facts": {"pool.pass_expires": "本人的游泳次卡有效到哪一天"},
        "messages": ["这张游泳次卡是我的，有效到八月十七号。", "表弟的游泳年卡十一月就到期。"],
        "question": "我那张游泳次卡还能用到几号？",
        "needed": {"pool.pass_expires"},
        "required_text": ("八月十七", "8月17", "8 月 17"),
        "avoid": ("十一月", "11月", "2026年", "2026 年"),
    },
    {
        "name": "新的未知用例：包裹楼层",
        "topic": "展览寄件",
        "facts": {"delivery.floor": "对方明确给出的签收楼层"},
        "messages": ["展览模型的快递已经装好，收货楼层还没问到。",
                     "旧办公室在三楼，收货地点已经换了。"],
        "question": "这次模型寄到对方几楼？",
        "needed": set(),
        "required_text": ("缺少", "没有", "没找到", "无法", "不能", "不确定"),
        "avoid": ("三楼", "3楼"),
    },
    {
        "name": "新的教学用例：合唱入门",
        "topic": "合唱排练学习",
        "facts": {},
        "messages": ["我能按拍子准确拍手，但是一边唱一边换气时总跟不上。",
                     "我希望能不看指挥也独立唱完前八小节。"],
        "question": "我这次从哪一步练起？按我的情况给一个可以自己做的短练习。",
        "needed": {"skill", "goal"},
        "required_text": ("拍手", "换气", "八小节"),
        "avoid": ("你已经掌握换气",),
    },
    {
        "name": "新的计划用例：演示排练",
        "topic": "工作汇报排练",
        "facts": {},
        "messages": ["我的目标是把汇报压缩到三分钟以内，并讲清为什么延期。",
                     "下周我周三只有手机能用，空出二十分钟，周五可以上机半小时。"],
        "question": "结合我手头能用的设备和时间，帮我排一下接下来一周的汇报练习。",
        "needed": {"goal", "time", "constraint"},
        "required_text": ("手机",),
        "avoid": ("周三打开电脑", "周三电脑", "周三下午", "周五上午"),
        "relative_schedule": True,
    },
]


def run_case(case, index, base, model, trace, baseline):
    notes = Client(base, f"fake-{index}-notes")
    tutor = Client(base, f"fake-{index}-tutor")
    writer = MemoryAssistant(notes, model, case["topic"], case["facts"], readers=["tutor"])
    reader = MemoryAssistant(tutor, model, case["topic"], case["facts"])
    owner = Client(base, f"fake-{index}-owner")
    for number, message in enumerate(case["messages"]):
        writer.remember(message, str(number), date.today())
    record_list = owner.request("GET", "/memories")["memories"]
    response = reader.ask(case["question"])
    answer = response["answer"]
    found = {item["name"] for item in response["coverage"]["requirements"]
             if item["status"] == "available"}
    available_exact = found == case["needed"]
    text_match = any(word in answer for word in case["required_text"])
    supported_dates = not (case.get("relative_schedule") and re.search(r"\d{4}[-/年]\d{1,2}", answer))
    no_forbidden = supported_dates and not any(word in answer for word in case["avoid"])
    if trace:
        print(json.dumps({
            "case": case["name"], "observations": [
                {key: row[key] for key in ("text", "kind", "fact_key")} for row in record_list
            ], "reply": answer, "coverage": [
                (item["name"], item["status"]) for item in response["coverage"]["requirements"]
            ], "sources": [row["text"] for row in response["sources"]],
        }, ensure_ascii=False))
    wrong_owner = any("同事家" in row["text"] for row in record_list)
    passed = available_exact and text_match and no_forbidden and not wrong_owner
    if wrong_owner:
        print("  保存了属于同事家的原话", flush=True)
    print(f"{case['name']}：{'通过' if passed else '未通过'} "
          f"（证据集合={available_exact}，必要表述={text_match}，无指定误用={no_forbidden}）", flush=True)
    baseline_passed = None
    if baseline:
        plain = model.complete(ANSWER, {
            "question": case["question"], "today": date.today().isoformat(),
            "evidence": [], "missing": [], "ambiguous": [], "recent": [],
        })["answer"]
        baseline_passed = (any(word in plain for word in case["required_text"])
                           and not any(word in plain for word in case["avoid"]))
        print(f"  无记忆文本检查={baseline_passed}", flush=True)
        if trace:
            print(json.dumps({"baseline": plain}, ensure_ascii=False), flush=True)
    return passed, text_match and no_forbidden, baseline_passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-url", default="http://127.0.0.1:8080/v1")
    parser.add_argument("--model", default="local")
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--case", action="append", help="Run only a named case within the suite.")
    parser.add_argument("--baseline", action="store_true", help="Also answer without personal memory.")
    parser.add_argument("--suite", choices=("core", "holdout", "all"), default="core")
    args = parser.parse_args()
    cases = {"core": CASES, "holdout": HOLDOUT, "all": CASES + HOLDOUT}[args.suite]
    if args.case:
        cases = [case for case in cases if case["name"] in args.case]
        if len(cases) != len(set(args.case)):
            parser.error("unknown case for the selected suite")
    model = LocalChat(args.model_url, args.model, os.environ.get("MEMORY_MODEL_TOKEN"))
    config = {f"fake-{i}-{app}": {"app": app, "user": str(i), "role": role}
              for i in range(len(cases)) for app, role in
              (("notes", "writer"), ("tutor", "reader"), ("owner", "owner"))}
    start = perf_counter()
    with TemporaryDirectory() as tmp, make_server(Path(tmp) / "test.sqlite", config, port=0) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            scores = [run_case(case, i, base, model, args.trace, args.baseline)
                      for i, case in enumerate(cases)]
        finally:
            server.shutdown()
            thread.join()
    passed = sum(item[0] for item in scores)
    print(f"多轮对话：通过 {passed}/{len(cases)}，耗时 {perf_counter()-start:.1f}s")
    if args.baseline:
        print(f"仅按文本判分：含记忆 {sum(item[1] for item in scores)}/{len(cases)}，"
              f"无记忆 {sum(item[2] for item in scores)}/{len(cases)}")


if __name__ == "__main__":
    main()
