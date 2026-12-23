"""Blind, closed-vocabulary classification of unrelated synthetic practice notes."""
import json
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request
from personal_memory import projects
from personal_memory.assistant import LocalChat
from personal_memory.workspace import Library,OWNER

CASES=[
    ("求一个连续函数的极限，我把复杂表达式设成一个新变量再求值。","函数极限","表达式变形","换元法"),
    ("为证明这个极限不为零，我找到一条趋近路径让它恒为一。","函数极限","否定结论","反例法"),
    ("算定积分时我用新的变量整体替换根式。","定积分","表达式变形","换元法"),
    ("算曲线围成的面积时我先求所有交点，在每一段分别积分。","定积分","分段处理","划分区间"),
    ("我对这道中值定理证明题先核实端点相等、闭区间连续及内部可导。","中值定理","检查前提","条件核对"),
    ("要说明去掉中值定理的可导条件后结论会失效，我拿绝对值函数举例。","中值定理","否定结论","反例法"),
    ("查找有序数组中第一个达标项，我每次看中间值，排除另一半。","有序查找","定位边界","二分法"),
    ("用二分搜索前我检查输入序列是否已经排好序。","有序查找","检查前提","条件核对"),
    ("统计班级名单每种姓氏出现几次，我逐人给对应格子加一。","频次统计","分类计数","桶计数"),
    ("排查咖啡变苦的原因，我只调整水温，豆子和冲泡时间不动。","冲泡","排查原因","控制变量"),
    ("找出照片变糊的原因，我固定焦距和光圈，测试了三种快门时间。","摄影","排查原因","控制变量"),
    ("剪辑视频前我对照发布平台逐项检查分辨率、比例和时长是否合规。","视频剪辑","检查前提","条件核对"),
]
KEYS=("knowledge","ability","method")


def generate(url):
    client=LocalChat(url,"local")
    labels={k:sorted({r[i+1] for r in CASES}) for i,k in enumerate(KEYS)}
    schema=dict(type="object",required=list(KEYS),additionalProperties=False,
                properties={k:dict(type="string",enum=v) for k,v in labels.items()})
    prompt="从选项中各选一项。knowledge 是具体领域或知识点，ability 是考察能力，method 是实际使用的做法。"+json.dumps(labels,ensure_ascii=False)
    out=[]
    for text,*_ in CASES:
        payload={"model":"local","temperature":0,"max_tokens":110,
                 "response_format":{"type":"json_schema","json_schema":{"name":"Facets","schema":schema}},
                 "messages":[{"role":"system","content":prompt},{"role":"user","content":text}]}
        req=Request(client.url,data=json.dumps(payload).encode(),headers=client.headers)
        with client.opener.open(req,timeout=90) as reply:
            raw=json.loads(reply.read())["choices"][0]["message"]["content"]
        try:
            out.append(json.loads(raw))
        except ValueError:
            out.append({})
    return out


def evaluate(predictions):
    assert len(predictions)==len(CASES)
    correct=[0]*3
    exact=saved=0
    with TemporaryDirectory() as tmp:
        lib=Library(Path(tmp)/"trial.db")
        t=lib.dispatch("POST","/projects",dict(title="合成练习",goal="检查分类"))
        for i,((text,*expected),p) in enumerate(zip(CASES,predictions)):
            tags=[p.get(k,"") for k in KEYS]
            for j in range(3):
                correct[j]+=int(tags[j]==expected[j])
            if tags==expected:
                exact+=1
            else:
                print(i+1,tags,expected)
            if all(tags):
                values=dict(zip(KEYS,tags))
                r=lib.dispatch("POST","/projects/entry",dict(task_id=t["id"],title=f"练习 {i}",kind="attempt",
                    body=text,occurred_on="2026-01-01",**values))
                row=lib.dispatch("POST","/projects/read",dict(task_id=t["id"],id=r["id"]))
                saved+=int(all(row[k]==v for k,v in values.items()) and row["body"]==text)
        print("correct by facet",correct,"exact",exact,"saved intact",saved)


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--model-url")
    parser.add_argument("--cache",type=Path,required=True)
    args=parser.parse_args()
    if args.model_url:
        args.cache.write_text(json.dumps(generate(args.model_url),ensure_ascii=False,indent=2),encoding="utf8")
    evaluate(json.loads(args.cache.read_text(encoding="utf8")))
