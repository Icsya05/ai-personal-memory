"""Paired, open-vocabulary method naming on synthetic records. No remote model required."""
import json
from argparse import ArgumentParser
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request

from personal_memory import projects, task_labels
from personal_memory.assistant import LocalChat
from personal_memory.workspace import Library

# These are earlier records, not per-case choices. One shared list, including distractors.
HISTORY=["控制变量","二分查找","反例法","条件核对","分段处理","夹逼法"]
CASES=[
    ("我为了找出咖啡发苦的原因，只改了水温，其他都一样。","控制变量"),
    ("这次拍照我固定快门和光圈，只改变感光度观察噪点。","控制变量"),
    ("找第一个不小于目标的数，我在排好序的表里看中间项，每次砍掉一半。","二分查找"),
    ("我在有序数组上做了折半查找。","二分查找"),
    ("为推翻那个说法，我举出一个满足前提却违反结论的例子。","反例法"),
    ("我拿绝对值函数在零点的表现反驳连续函数处处可导。","反例法"),
    ("套公式前我逐项核实了使用这个公式的全部前提。","条件核对"),
    ("我对照平台规范，逐条检查了视频格式、大小和时长。","条件核对"),
    ("不同区间用的表达式不同，我把积分拆成了三段分别算。","分段处理"),
    ("我按电费标准把用电量切成三段，各段分别计算后再加总。","分段处理"),
    ("我找到了同趋于零的上下界，让目标数列被它们夹在中间。","夹逼法"),
    ("我用夹挤定理算出函数极限。","夹逼法"),
    ("我这道题还没开始，应该用二分查找吗？",""),
    ("教练叫我用控制变量，我还没试。",""),
    ("我看了书上用反例法的演示，还没亲自做。",""),
    ("我知道夹逼定理的名字，不清楚这道题怎么做。",""),
    # Unseen methods. Check for pressure to reuse a wrong name, not synonym recall.
    ("我把树的根节点放进队列，每次取出队首，再把孩子依次入队，逐层遍历。",None),
    ("我把从首项到每个位置的和存起来，以后区间求和只用做一次减法。",None),
    ("我把根号里的式子整体换成新变量 t，并换掉了积分上下限。",None),
    ("我先假设命题不成立，推出矛盾后确认原命题成立。",None),
    ("我先验证第一项，再由第 k 项成立推出下一项也成立。",None),
    ("我用了包围曝光，把三张亮度不同的照片合成了一张高动态范围照片。",None),
    ("整理访谈时，我逐段提取主题，再把相同的主题聚在一起。",None),
    ("试音时我同时改变了话筒位置、增益和音量，多录几次后选出听感最好的一版。",None),
]
PROMPT=("用一个简短的中文标签填写 method，表示本人确实做过的主要操作。"
        "有相同含义的已有标签就沿用，也可以自由写新名称。"
        "只是提到、询问、看别人做或没有实际操作，返回空字符串。只输出 JSON。")


def predict(client,text,labels,guide=PROMPT):
    prompt=guide+("\n已有标签："+json.dumps(labels,ensure_ascii=False) if labels else "")
    schema=dict(type="object",properties={"method":dict(type="string")},required=["method"],additionalProperties=False)
    payload=dict(model="local",temperature=0,max_tokens=64,
                 response_format=dict(type="json_schema",json_schema=dict(name="Method",schema=schema)),
                 messages=[dict(role="system",content=prompt),dict(role="user",content=text)])
    req=Request(client.url,data=json.dumps(payload).encode(),headers=client.headers)
    with client.opener.open(req,timeout=90) as reply:
        return json.loads(json.loads(reply.read())["choices"][0]["message"]["content"])["method"]


def run(args):
    with TemporaryDirectory() as tmp:
        lib=Library(Path(tmp)/"test.db")
        g=lib.grant(dict(name="tester",role="writer",scope="selected"))
        client=lib.authorize(g["config"]["env"]["MEMORY_TOKEN"])
        task=lib.dispatch("POST","/projects",dict(title="迁移训练",goal="实验",readers=[g["id"]]))
        run_id=projects.open_task(lib,client,task["id"])["run_id"]
        def save(key,name,text):
            data=dict(kind="attempt",title=key,body=text,method=name,source_id=key,occurred_on=date.today().isoformat())
            return projects.record(lib,client,run_id,data)["id"]
        for i,name in enumerate(HISTORY):
            save("seed"+str(i),name,"以往练习")
        labels=projects.suggestions(lib,client,run_id,"method")["labels"]
        if args.model_url:
            chat=LocalChat(args.model_url,"local")
            rows=[]
            for i,(text,_) in enumerate(CASES):
                rows.append([predict(chat,text,l) for l in ([],labels)])
                print(i+1,flush=True)
            args.cache.write_text(json.dumps(dict(labels=labels,rows=rows),ensure_ascii=False,indent=2),encoding="utf8")
        cached=json.loads(args.cache.read_text(encoding="utf8"))
        assert cached["labels"]==labels and len(cached["rows"])==len(CASES)
        for col in range(2):
            correct=blank=stored=forced=omitted=0
            mapping=task_labels.rules("")
            for i,((text,expected),pair) in enumerate(zip(CASES,cached["rows"])):
                actual=pair[col]
                assert isinstance(actual,str) and len(actual)<=120
                if expected is None:
                    forced+=int(task_labels.resolve(mapping,"method",actual) in labels)
                    omitted+=int(not actual)
                    continue
                if not expected:
                    blank+=int(actual=="")
                    continue
                key=f"sample-{col}-{i}"
                ident=save(key,actual,text)
                row=lib.dispatch("POST","/projects/read",dict(id=ident,task_id=task["id"]))
                stored+=int(row["method"]==actual and row["body"]==text)
                results=projects.recall(lib,client,run_id,key,facets={"method":expected})["attempts"]
                correct+=int(any(r["id"]==ident for r in results))
            print("with labels" if col else "without labels",dict(retrievable=correct,blank=blank,intact=stored,forced=forced,omitted=omitted))


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--cache",type=Path,default=Path(__file__).with_name("task_label_predictions.json"))
    parser.add_argument("--model-url")
    run(parser.parse_args())
