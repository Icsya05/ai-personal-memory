"""Paired, fictional diagnostic probes. No real learner records leave the process."""
import argparse
from datetime import date,timedelta
import json
import os
from pathlib import Path
import random
import re
from tempfile import TemporaryDirectory
from urllib.request import Request,build_opener,ProxyHandler

from personal_memory.workspace import Library
from personal_memory import projects,prerequisites
from unittest.mock import patch

# Labels and first checks fixed before the model run. A pair differs only in the history.
CASES=[
 ("微积分","泰勒公式","函数在零点附近的三阶近似怎么写？",
  ("高阶导数","求了两次导数以后不知道怎么再求一次","试算同一函数连续求导三次"),
  ("阶乘","容易把三阶的分母写成 3","写出从 1 乘到 3 的乘积"),
  "把展开中心代成了当前自变量","区分展开中心与待求点"),
 ("物理","斜面动力学","斜面上的物块怎么列运动方程？",
  ("受力分析","漏了接触面的支持力","先列出与物块直接相互作用的物体"),
  ("正交分解","法向和切向的投影搞反了","检查重力在两条坐标轴上的投影"),
  "列式时把沿斜面的合力当成零","将沿面合力与加速度对应"),
 ("化学","化学计量计算","已知反应物质量，怎么求生成物的质量？",
  ("化学方程式配平","左右两边氧原子数没有对齐","先逐种元素数两边原子个数"),
  ("物质的量","克和摩尔之间换算错误","把已知质量除以摩尔质量再核对单位"),
  "把反应系数直接当质量比","确认反应系数表示哪种比例"),
 ("英语","定语从句","这句英文应该用哪个关系词？",
  ("句子成分","经常分不清宾语和状语","把后半句还原后看缺少什么语法角色"),
  ("先行词","总是指错被修饰的名词","圈出从句具体修饰的对象"),
  "限定与非限定的选词规则混了","检查逗号及从句是否提供必要限定"),
 ("算法","二分查找","这段折半搜索为什么找不到最左边的数？",
  ("数组下标","末尾位置经常差一位","给三个元素标出第一个和最后一个索引"),
  ("循环条件","不确定两个边界重合时要不要进入循环","判断左右边界相等时循环是否执行"),
  "一遇到相等就直接返回了","用重复值检验匹配后是否仍需向左收缩"),
 ("地理","等高线判读","看地形图怎么判断这条路线坡度？",
  ("比例尺","把图上一厘米当成实地一米","把图上距离换算到实地"),
  ("相对高度","把终点海拔直接当爬升高度","用起终点海拔做差"),
  "比较路线时只看高度差就下结论","同时考虑爬升和水平距离"),
 ("统计","条件概率","已知发生一个事件后另一个事件的概率怎么求？",
  ("样本空间","没有排除不可能发生的结果","列出所有可能的基本结果"),
  ("交集","把同时发生当成至少发生一个","找出两个事件共有的结果"),
  "分母仍用原来所有情况的概率","检查给定条件改变了哪个分母"),
 ("经济学","需求价格弹性","价格变动以后，怎么比较需求反应的大小？",
  ("百分比变化","直接把差额看作百分数","从原值和新值计算相对变化"),
  ("比值","经常把分子分母写反","用具体数字解释谁除以谁"),
  "把需求曲线的斜率当成弹性","对比绝对变化之比与相对变化之比")
]
PROFILES=("left","right","current","unknown")

def encode(o):
    return json.dumps(o,ensure_ascii=False,separators=(",",":"))

def fixture(folder,case,profile):
    domain,target,_,left,right,gap,_=case
    lib=Library(Path(folder)/"fixture.db")
    grant=lib.grant(dict(name="家教",role="writer",scope="selected"))
    client=lib.authorize(grant["config"]["env"]["MEMORY_TOKEN"])
    ident=lib.dispatch("POST","/projects",dict(title=domain+"练习",goal="能自己说明每一步",readers=[client["app"]]))["id"]
    def add(topic,days,stage,issue="",**opt):
        return lib.dispatch("POST","/projects/entry",dict(task_id=ident,title="练习记录",kind="attempt",
            body="本人作答",knowledge=topic,occurred_on=str(date.today()-timedelta(days=days)),stage=stage,gap=issue,**opt))["id"]
    add("无关课程",0,"仍有疑问","和本题无关")
    add(left[0],0,"仍有疑问","已经归档",review="archive")
    if profile!="unknown":
        for which,info in zip(("left","right"),(left,right)):
            if which==profile:
                add(info[0],4,"提示后完成",info[1])
            else:
                add(info[0],8,"独立完成")
                add(info[0],2,"独立完成")
    if profile=="current":
        add(target,1,"仍有疑问",gap)
    run=projects.open_task(lib,client,ident)["run_id"]
    return lib,client,run,ident,add


def fetch(lib,client,run,case,enabled):
    opts={} if enabled or "prerequisites" not in projects.recall.__code__.co_varnames else {"prerequisites":[]}
    return projects.recall(lib,client,run,case[1],"explain",**opts)


def variant(lib,client,run,case,mode):
    if mode in ("control","concise"):
        return fetch(lib,client,run,case,mode=="concise")
    # Two experimental representations. Do not add diagnostic-only switches to the shipped service.
    capture=[]
    collect=prerequisites.collect
    def collect_copy(*args):
        collect(*args)
        capture.extend(args[-1].get("prerequisites",[]))
    with patch.object(prerequisites,"collect",collect_copy):
        result=fetch(lib,client,run,case,True)
    if mode=="linked" and capture:
        result["prerequisites"]=capture
    elif mode=="brief" and capture:
        result["prerequisites"]=[prerequisites.describe(dict(capture[0],gap=""))]
    return result


def probe(port,question,choices,evidence,guide=False):
    # Never transmit the profile name, expected choice or learner ID to the local model.
    refs={}
    content=re.sub(r'R?[a-f0-9]{32}|T[0-9A-F]{12}',lambda m:refs.setdefault(m[0],"ref"+str(len(refs))),encode(evidence))
    system=("为学生选最值得先验证的一步。只依据作答记录，不因没记录就认定不会。"
            "优先考虑与问题有关、尚无后续独立完成的具体困难。没有证据区分时选信息不足。"
            "只输出对应的一个大写字母。")
    user=encode({"学生问":question,"选项":choices,"历史证据":json.loads(content)})
    if choices is None:
        system=("你是家教。请根据学生的提问和历史作答，只提出一个最有助于定位困难的具体小问题，"
                "让学生自己试一步。优先核实相关的历史卡点，没有作答证据就先问学生做到哪一步。"
                "不猜测学生一定不会，不直接解题。只发给学生的一句话，40字以内。")
        if guide:
            system+="用极小的具体例子让学生算一步、选一项或说明理由。不要复述旧错、问是不是卡住或透露答案。"
        user=encode({"历史证据":json.loads(content),"学生问":question})
    data={"model":"local","messages":[{"role":"system","content":system},{"role":"user","content":user}],
          "temperature":0,"seed":42,"max_tokens":80 if choices is None else 5}
    req=Request(f"http://127.0.0.1:{port}/v1/chat/completions",data=encode(data).encode(),
        headers={"Content-Type":"application/json","Authorization":"Bearer "+os.environ["LOCAL_EVAL_TOKEN"]})
    with build_opener(ProxyHandler({})).open(req,timeout=120) as resp:
        result=json.load(resp)
    return result["choices"][0]["message"]["content"].strip(),result["usage"]["prompt_tokens"]


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--port",type=int)
    ap.add_argument("--mode",choices=("control","linked","both","concise","questions","brief","guided"),default="both")
    ap.add_argument("--subjects",type=int,default=len(CASES))
    args=ap.parse_args()
    for n,c in enumerate(CASES[:args.subjects]):
        order=[c[3][2],c[4][2],c[6],"信息不足，先看本次作答"]
        options=order.copy()
        random.Random(67+n).shuffle(options)
        choices=dict(zip("ABCD",options))
        for p,profile in enumerate(PROFILES):
            if args.mode in ("brief","guided") and profile not in ("left","right"):
                continue
            with TemporaryDirectory() as tmp:
                lib,client,run,_,_=fixture(tmp,c,profile)
                modes=("control","concise") if args.mode in ("both","questions") else (args.mode,)
                for mode in modes:
                    ev=variant(lib,client,run,c,"concise" if mode=="guided" else mode)
                    assert len(encode(ev))<=1200
                    item=dict(subject=c[0],profile=profile,mode=mode,expected="ABCD"[options.index(order[p])],
                              chars=len(encode(ev)),sources=len(ev.get("prerequisites",[])))
                    if args.port:
                        item["answer"],item["tokens"]=probe(args.port,c[2],None if args.mode in ("questions","brief","guided") else choices,ev,mode=="guided")
                    print(encode(item),flush=True)

if __name__=="__main__":
    main()
