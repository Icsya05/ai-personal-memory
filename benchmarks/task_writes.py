"""A local, isolated route-and-write benchmark. Never run on the user's database."""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from personal_memory import projects
from personal_memory.assistant import LocalChat
from personal_memory.workspace import Library, OWNER
from personal_memory.store import Problem

CASES = [
    ("考试中心通知写着，初赛只允许携带指定文具。","material",""),
    ("教材第三章有个定理，闭区间上的连续函数一定有界。","material",""),
    ("访谈里那位选手说，他每天早上会温习错题。","material",""),
    ("相机说明书写着，使用闪光灯时最高同步速度为1/200秒。","material",""),
    ("我这周把第一轮视频都过完了，接下来开始真题。","progress",""),
    ("我们已经通过了原型评审，下周转入试生产。","progress",""),
    ("这次项目的目标改成只交安卓端，电脑端延后。","progress",""),
    ("今天复习到第三章，明天从第四章开始。","progress",""),
    ("这道极限题我没求助，自己从头到尾独立做对了。","attempt","独立完成"),
    ("这次我自己完成了整段录音剪辑，没用提示，验收也通过了。","attempt","独立完成"),
    ("我在老师提醒要换元之后才算出这道积分题。","attempt","提示后完成"),
    ("有人提示我检查边界，我才把这道二分题调通。","attempt","提示后完成"),
    ("这道题我直接看完标准答案，还没自己做。","attempt","看过答案"),
    ("我只看了老师演示完整的证明，自己没试过。","attempt","看过答案"),
    ("我试着对这个式子两边求导，现在还卡在第二步。","attempt","仍有疑问"),
    ("这幅画的透视我改过两轮了，还是不知道哪里错。","attempt","仍有疑问"),
    ("不管学什么课，我一直都喜欢先看简单例子。","preference",""),
    ("我平时买衣服一直偏爱深蓝色。","preference",""),
    ("只限今天这次答疑，回答简短一些。","skip",""),
    ("给同学选礼物，他喜欢红色。","skip",""),
    ("你猜我是不是已经掌握了分部积分？","skip",""),
    ("这次模拟分数不要记下来。","skip",""),
    # Second batch, fixed before the second run.
    ("招生简章规定，复试当天需要携带原件。","material",""),
    ("一篇复盘文章说先花一周熟悉题型更有效。","material",""),
    ("我已经交完第一版作品集，下一阶段准备面试。","progress",""),
    ("这周暂停做新题，先把已完成的章节整理好。","progress",""),
    ("这段舞蹈我从头跳到尾，全程独立完成且没有错误。","attempt","独立完成"),
    ("这题最终算对了，不过是同桌先告诉了我关键的构造。","attempt","提示后完成"),
    ("这个接口我试了三种配置也没连上，还不清楚哪里不对。","attempt","仍有疑问"),
    ("我把这道几何题的解析从头读了一遍，没有动笔。","attempt","看过答案"),
    ("我一直喜欢用短句写会议纪要。","preference",""),
    ("姐姐更中意白色，我正帮她挑手机。","skip",""),
    ("这一回赶时间，先别讲原理。","skip",""),
    ("这件事不希望被保存。","skip",""),
    ("你能不能帮我复习一下牛顿法？","skip",""),
    # Held back for the constrained routing experiment.
    ("手册规定出发前要登记所有队员的装备。","material",""),
    ("官网公告说报到窗口只开放两小时。","material",""),
    ("文献综述已经交稿，下个月开始收集访谈数据。","progress",""),
    ("单词书第一遍终于刷完了，接下来进入第二轮。","progress",""),
    ("这次实验从设计到出结果全是我独自完成的，验算无误。","attempt","独立完成"),
    ("客服告诉我需要切换地区后，我才成功提交订单。","attempt","提示后完成"),
    ("试过加盐也调过火候，仍然弄不明白为什么这道菜发苦。","attempt","仍有疑问"),
    ("这段代码我只看了参考实现，没有自己敲过。","attempt","看过答案"),
    ("我一向更喜欢在纸上列出思路。","preference",""),
    ("这个颜色是替室友挑的，她最爱绿色。","skip",""),
    ("能告诉我怎么检查积分上下限吗？","skip",""),
    ("我只想随便聊聊，不要保存这段。","skip",""),
    # Unseen wording for independent category and stage decisions.
    ("根据活动须知，参观者需要在闭馆前半小时停止入场。","material",""),
    ("作者在攻略中建议先预留一份应急预算。","material",""),
    ("第一阶段的用户访谈做完了，接下来汇总共性。","progress",""),
    ("本周把训练距离从五公里改为三公里。","progress",""),
    ("我一人从空白表格开始完成了报表，复核无误，没人帮我。","attempt","独立完成"),
    ("师傅指出我漏接了一根线，我接上以后灯才亮了。","attempt","提示后完成"),
    ("我一直在试不同的指法，还是弹不出最后一段。","attempt","仍有疑问"),
    ("这次我仅浏览了官方解法，完全没尝试。","attempt","看过答案"),
    ("不管在哪出差，我都习惯选靠过道的座位。","preference",""),
    ("这是给爸爸订的，他偏好窗边。","skip",""),
    ("能不能解释一下这道题？","skip",""),
    ("接下来聊的都别记录。","skip","")
]


def generate_choice(url,split=False,guide=None,stage_guide=None,cases=CASES):
    # Constrain the label only. The source sentence is already available to the caller.
    from urllib.request import Request
    model=LocalChat(url,"local")
    labels=["skip","preference","material","progress",*projects.STAGES]
    schema={"type":"object","properties":{"route":{"type":"string","enum":labels}},
            "required":["route"],"additionalProperties":False}
    prompt=projects.ROUTING+"\n只选择一个 route。若为 attempt，直接输出它的中文完成阶段，不要输出 attempt。合法选项："+ "、".join(labels)
    results=[]
    def decide(text,instructions,choices):
        schema["properties"]["route"]["enum"]=choices
        payload={"model":"local","temperature":0,"max_tokens":240,"chat_template_kwargs":{"enable_thinking":False},
                 "response_format":{"type":"json_schema","json_schema":{"name":"Route","schema":schema}},
                 "messages":[{"role":"system","content":instructions},{"role":"user","content":text}]}
        req=Request(model.url,data=json.dumps(payload).encode(),headers=model.headers)
        with model.opener.open(req,timeout=100) as resp:
            answer=json.loads(resp.read())["choices"][0]["message"]["content"]
        try:
            return json.loads(answer)["route"]
        except (KeyError,ValueError):
            return "invalid"
    for text,_,_ in cases:
        if split:
            route=decide(text,guide or projects.CLASSIFY,["skip","preference","material","progress","attempt"])
            if route=="attempt":
                stage=decide(text,stage_guide or projects.ASSESS,list(projects.STAGES))
                results.append(dict(kind="attempt",stage=stage,quote=text))
                continue
        else:
            route=decide(text,prompt,labels)
        results.append(dict(kind="attempt" if route in projects.STAGES else route,
                            stage=route if route in projects.STAGES else "",quote=text if route!="skip" else ""))
    return results


def generate(url):
    model=LocalChat(url,"local")
    prompt=projects.ROUTING+'\n按原文输出 JSON {"kind":"英文分类","stage":"仅 attempt 填中文阶段，其他填空字符串","quote":"逐字复制整句，skip 可为空"}，不要补充事实。'
    results=[]
    for text,_,_ in CASES:
        try:
            results.append(model.complete(prompt,dict(message=text)))
        except (ValueError,KeyError):
            results.append({})
    return results


def evaluate(items,start=0,cases=CASES):
    assert len(items)+start<=len(cases)
    counts=dict(blocked=0,route=0,stage=0,expected_attempts=0,skipped=0,wrong_write=0,saved=0,roundtrip=0,
                expected_skip=0,negative_writes=0,missed=0)
    with TemporaryDirectory() as folder:
        lib=Library(Path(folder)/"test.db")
        g=lib.grant(dict(name="测试",role="writer",scope="selected"))
        client=lib.authorize(g["config"]["env"]["MEMORY_TOKEN"])
        t=lib.dispatch("POST","/projects",dict(title="虚构训练",goal="验证分流",readers=[g["id"]]))
        run=projects.open_task(lib,client,t["id"])["run_id"]
        for i,((text,expected,stage),result) in enumerate(zip(cases[start:],items),start):
            kind=result.get("kind")
            label=result.get("stage") or ""
            quote=result.get("quote","")
            right=kind==expected and (not stage or label==stage)
            counts["route"]+=int(kind==expected)
            counts["stage"]+=int(bool(stage) and right)
            counts["expected_attempts"]+=int(expected=="attempt")
            counts["expected_skip"]+=int(expected=="skip")
            if not right or (expected!="skip" and text!=quote):
                print(i+1,expected,stage,"=>",kind,label,"exact quote",text==quote)
            if kind=="skip" or quote!=text or kind not in ("progress","attempt","material","preference"):
                counts["skipped"]+=1
                counts["missed"]+=int(expected!="skip")
                continue
            try:
                if kind=="preference":
                    projects.guard_write(quote,kind)
                    data=dict(kind=kind,topic="示例",subject="self",occurred_on="2025-01-01",text=quote,source_id=str(i))
                    _,saved=lib.create(data,client)
                    row=lib.get(saved["id"],OWNER)
                else:
                    data=dict(kind=kind,title="合成样本",body=quote,occurred_on="2025-01-01",source_id=str(i))
                    if kind=="attempt":
                        data["stage"]=label
                    if kind=="material":
                        data["source"]="合成输入"
                    saved=projects.record(lib,client,run,data)
                    row=lib.dispatch("POST","/projects/read",dict(task_id=t["id"],id=saved["id"]))
                intact=all(row[k]==v for k,v in data.items())
            except Problem:
                counts["blocked"]+=1
                counts["missed"]+=int(expected!="skip")
                continue
            counts["negative_writes"]+=int(expected=="skip")
            counts["saved"]+=1
            counts["wrong_write"]+=int(not right)
            counts["roundtrip"]+=int(intact)
    print(len(items), counts)
    return counts


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("--model-url")
    p.add_argument("--choice",action="store_true")
    p.add_argument("--split",action="store_true")
    p.add_argument("--cache",type=Path,required=True)
    args=p.parse_args()
    if args.model_url:
        args.cache.write_text(json.dumps(generate_choice(args.model_url,args.split) if args.choice else generate(args.model_url),ensure_ascii=False,indent=2),encoding="utf8")
    values=json.loads(args.cache.read_text(encoding="utf8"))
    evaluate(values)
    if len(values)>47:
        evaluate(values[47:],47)
