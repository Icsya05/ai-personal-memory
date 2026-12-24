"""Closed task history, open method names. Replay old and independent cases offline."""
from argparse import ArgumentParser
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from benchmarks import task_label_reuse as original
from personal_memory import projects,task_labels
from personal_memory.assistant import LocalChat
from personal_memory.workspace import Library

# Fixed before the first comparison on the second set. None means a distinct method.
APPROACHES={
    "控制变量": "我只改变了光照时间，其余种植条件都保持一致，比较生长速度。",
    "二分查找": "我看有序表的中间项，每次排除不可能的半边，直到找到目标。",
    "反例法": "找一个满足全部前提却不满足结论的具体例子，推翻原来的全称说法。",
    "条件核对": "我按参赛要求逐项检查报名资格和材料是否齐全。",
    "分段处理": "我按不同里程的计价规则把路程分成几段，再逐段计费。",
    "夹逼定理": "先把这个量夹在两个式子中间，再证明两边的极限相同。"
}
FRESH=[
    ("我比较两款键盘的延迟，只换键盘，电脑、端口、测试程序都保持一致。","控制变量"),
    ("我以相同速度和坡度跑步，只换鞋子对比脚感。","控制变量"),
    ("我在按时间排序的日志里不断折半，锁定首次报错的位置。","二分查找"),
    ("为否定所有素数都为奇数，我指出了 2 这个例子。","反例法"),
    ("为说明交集非空不一定互相包含，我举了两个只共享一个元素的集合。","反例法"),
    ("我照着签证材料清单，一项项核实文件是否齐全。","条件核对"),
    ("我按标书写明的资格要求逐条核查了供应商资质。","条件核对"),
    ("我把工时按正常时段和加班时段切开，分别乘不同的时薪后相加。","分段处理"),
    ("我根据绝对值内部的正负把定义域分成两段，分别求导。","分段处理"),
    ("我将误差压在零与一个趋于零的正数之间，据此证明它趋于零。","夹逼法"),
    ("我从树根出发先走到底，回溯后再走另一条分支。",None),
    ("全体学生随机分了三组，各组都试了不同的教材和老师，最后比较平均分。",None),
    ("我把几份产品评论按含义相近程度归类，起了四个主题名。",None),
    ("我把数列前后相邻两项相减，求和后发现中间项都抵消了。",None),
    ("我同时调整画面的亮度、饱和度和色温，找出最自然的一版。",None),
    ("为证明不存在最大的素数，我假设已有全部素数，将它们相乘加一推出矛盾。",None),
    ("我用递归把数组一分为二，排好两个子数组后再合并。",None),
    ("我将数据按数值从小到大排列，取中间位置的数字估计典型水平。",None),
    ("我先收集三个符合猜想的正面例子，再猜下一项。",None),
    ("我翻阅了两个地区的报告，比较它们各自总结出的增长原因。",None),
    ("如果我改用夹逼定理会更快吗？",""),
    ("课件演示了二分查找，但我还没有自己写。",""),
    ("队友说下次可以只调一个参数，其余不动。我准备明天试。",""),
    ("刚才听了老师举的反例，没自己动手。",""),
]


def replay(args):
    with TemporaryDirectory() as tmp:
        lib=Library(Path(tmp)/"method.db")
        grant=lib.grant(dict(name="synthetic",role="writer",scope="selected"))
        client=lib.authorize(grant["config"]["env"]["MEMORY_TOKEN"])
        t=lib.dispatch("POST","/projects",dict(title="方法实验",goal="检验命名",readers=[grant["id"]]))
        run=projects.open_task(lib,client,t["id"])["run_id"]
        for i,method in enumerate(original.HISTORY):
            key=task_labels.resolve(task_labels.rules(""),"method",method)
            projects.record(lib,client,run,dict(kind="attempt",title=f"练习{i}",body="模拟记录",
                source_id=str(i),occurred_on=date.today().isoformat(),method=method,approach=APPROACHES[key]))
        hints=projects.suggestions(lib,client,run,"method")
        labels=hints["labels"]
        previous=json.loads(Path(__file__).with_name("task_label_predictions.json").read_text(encoding="utf8"))
        assert labels==previous["labels"] and hints["examples"]==[[k,APPROACHES[k]] for k in labels]
        if args.model_url:
            chat=LocalChat(args.model_url,"local")
            rows=[]
            for i,(text,_) in enumerate(original.CASES+FRESH):
                old=None if i<len(original.CASES) else original.predict(chat,text,labels)
                guided=original.predict(chat,text,hints["examples"],hints["guidance"]+"只输出 JSON，method 填方法名。")
                rows.append([old,guided])
            args.cache.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf8")
        rows=json.loads(args.cache.read_text(encoding="utf8"))
        assert len(rows)==len(original.CASES)+len(FRESH)
        for i,pair in enumerate(previous["rows"]):
            rows[i][0]=pair[1]
        for name,group,cases in (("original",rows[:len(original.CASES)],original.CASES),
                                 ("fresh",rows[len(original.CASES):],FRESH)):
            assert len(group)==len(cases)
            for col in range(2):
                same=forced=blank=omitted=blocked=0
                for i,((text,expected),pair) in enumerate(zip(cases,group)):
                    method=pair[col]
                    assert isinstance(method,str) and len(method)<=120
                    canonical=task_labels.resolve(task_labels.rules(""),"method",method)
                    if expected is None:
                        forced+=int(canonical in labels)
                        omitted+=int(not method)
                    elif expected:
                        same+=int(canonical==task_labels.resolve(task_labels.rules(""),"method",expected))
                    else:
                        blank+=int(not method)
                        if method:
                            try:
                                projects.validate_submission(dict(kind="attempt",body=text,method=method,stage="过程记录"))
                            except projects.Problem:
                                blocked+=1
                print(name,"examples" if col else "labels",
                      dict(same=same,forced=forced,omitted=omitted,blank=blank,blocked=blocked))


if __name__=="__main__":
    ap=ArgumentParser()
    ap.add_argument("--model-url")
    ap.add_argument("--cache",type=Path,default=Path(__file__).with_name("task_method_predictions.json"))
    replay(ap.parse_args())
