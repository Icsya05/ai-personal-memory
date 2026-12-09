"""Compare three retrieval routes on the same fictional Chinese records."""
import argparse
from collections import Counter
from pathlib import Path
from time import perf_counter

from .embeddings import LocalE5
from .retrieval import STRATEGIES, search


FACTS = [
    ("offline", "客户活动", "沿海展厅的无线信号中断，我们切换到电脑里预存的样例，发布演示顺利完成。"),
    ("gift", "妈妈生日", "妈妈明确说金属项链戴着皮肤不舒服，更喜欢柔软的织物配饰。"),
    ("split", "观景台", "每读入一条道路，就比较相邻两座山的高度，直接淘汰较矮的观景台。整条道路之后无需保存。"),
    ("review", "预算审批", "上次签署场地合同前，财务要求先把人均成本单独列出来，补完后才批。"),
    ("schedules", "算法练习", "下周二和周四晚上有各二十分钟空档。周二要在公交上，只能看手机。"),
    ("empty", "折半查找", "写过有序数组折半。空数组让我的程序崩溃，因为读取了不存在的元素。"),
    ("shared", "项目交接", "临时请假时，我交给接手人待办清单和每件事的背景，省掉了重复确认。"),
    ("vegetarian", "聚餐", "新同事说不吃任何肉类和鱼，点餐时要留可选的素食。"),
    ("backup", "照片管理", "我每月把相机里的照片复制到移动硬盘，平时整理家庭相册用。"),
    ("presentation", "演讲排练", "上次路演说话太快，排练时每一页都留出停顿。"),
    ("reference", "快递", "给妈妈寄生日贺卡时，曾把收件地址的楼层写错。"),
    ("contract", "合同管理", "场地合同的打印件保存在蓝色文件夹里。"),
]
CASES = [
    ("同义表达", "明天在外面推介新品，那里不一定能上网，过去有什么经验？", "offline"),
    ("同义表达", "给母亲挑条围脖，她戴什么材质比较舒适？", "gift"),
    ("同义表达", "审批活动经费的时候，之前被要求补哪一项？", "review"),
    ("同义表达", "以前做二分搜索，什么边界输入让代码出错？", "empty"),
    ("计划线索", "想找下星期可以集中刷题的时间，什么时候方便？", "schedules"),
    ("项目续接", "同事要替我接班几天，之前怎样让人迅速接手？", "shared"),
    ("跨场景", "签到要用云端表单，现场手机可能没有信号。有什么过去的经验可借鉴？", "offline"),
    ("跨场景", "每种字母都已经知道出现几次了，能否少扫描几遍，把贡献直接记进对应的位置？", "split"),
    ("应返回空", "用什么工具能测家里花盆的土壤酸碱度？", None),
    ("应返回空", "我爸的新眼镜需要配成多少度？", None),
    ("应返回空", "去年机场改签的费用是多少？", None),
    ("应返回空", "妈妈现在的住址是什么？", None),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--threshold", type=float, default=0.87)
    args = parser.parse_args()
    model = LocalE5(args.model)
    records = [
        {"id": key, "topic": topic, "text": text, "kind": "experience", "subject": "self"}
        for key, topic, text in FACTS
    ]
    totals = {strategy: Counter() for strategy in STRATEGIES}
    for label, query, expected in CASES:
        print(f"{label} | {query} | 期望={expected or '空'}")
        for strategy in STRATEGIES:
            start = perf_counter()
            found = search(records, {"query": query, "strategy": strategy, "limit": 3}, model, args.threshold)
            summary = totals[strategy]
            summary["time"] += perf_counter() - start
            ids = [entry["id"] for entry in found]
            if expected is None:
                summary["empty"] += not ids
            else:
                summary["top1"] += bool(ids) and ids[0] == expected
                summary["top3"] += expected in ids
            print(f"  {strategy:<8} {', '.join(ids) or '空'}")
    for strategy, total in totals.items():
        print(f"{strategy}: top1={total['top1']}/8, top3={total['top3']}/8, "
              f"正确返回空={total['empty']}/4, 平均每次={1000 * total['time'] / len(CASES):.0f}ms")


    print("人工提炼方法的小实验（不计入上述分数）")
    show_analogy_example(model)


def show_analogy_example(model):
    query = next(query for _, query, expected in CASES if expected == "split")
    abstract_query = "有没有处理一个输入后立即更新它影响的结果、之后不用再扫描这条输入的旧经验？"
    cue = " 思路：处理一次输入就直接更新受影响的结果，只保留中间状态，输入之后无需重复访问。"
    affected = [(key, topic + "。" + text) for key, topic, text in FACTS]
    for label, prompt, add_cue in (
        ("原问与原文", query, False),
        ("只补旧经历的方法", query, True),
        ("同时改写查询和补旧经历的方法", abstract_query, True),
    ):
        passages = [text + (cue if add_cue and key == "split" else "") for key, text in affected]
        scores = model(prompt, passages)
        order = sorted(zip(scores, (key for key, _ in affected)), reverse=True)
        rank = next(i for i, (_, key) in enumerate(order, 1) if key == "split")
        print(f"  {label}：观景台排第 {rank}/{len(order)}")


if __name__ == "__main__":
    main()
