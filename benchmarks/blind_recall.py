"""Generate queries without showing the caller any candidate, ID, or reference answer."""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmarks import unseen, method_recall
from personal_memory.assistant import LocalChat
from personal_memory.workspace import Library, OWNER
from personal_memory.embeddings import LocalE5
from personal_memory.transfer import INSTRUCTION


def suites():
    yield "supplement", [(str(i),*r) for i,r in enumerate(unseen.DATA)], [
        (q,None if target is None else str(target)) for q,_,target in unseen.CASES]
    yield "fresh", [(str(i),*r) for i,r in enumerate(unseen.DATA)], [
        ("要定制三百件纪念衫，怎样避免做完才发现尺码都不合适？","0"),
        ("左右手弹琴各自都挺顺，一合起来就卡壳。","1"),
        ("员工换设备会产生多份打卡记录，怎么知道今天实际来了多少人？","2"),
        ("我打算给旧照片上色，万一搞砸了还想找回原来的样子。","3"),
        ("八点到高铁站，洗漱半小时路上四十分钟，我最晚几点起床？","4"),
        ("照片突然糊了，最近光线和快门都换过，怎么判断是谁的影响？","5"),
        ("监控从某一帧开始一直黑屏，几万帧里怎么尽快找到黑屏的起点？","6"),
        ("仓管和财务各自统计出来的库存差了七件，怎么排查？","7"),
        ("怎么查看手机系统版本？",None),("半小时是多少秒？",None),
        ("请把「重复登记」翻译成英文。",None),("快门的英文怎么读？",None)]
    yield "existing",method_recall.RECORDS,[(q,t) for _,q,_,t in method_recall.CASES]


def generate(model):
    prompt=INSTRUCTION+'\n只输出一个 JSON 对象 {"method":"方法名"}。不适用就输出 {"method":""}。'
    output={}
    for name,_,cases in suites():
        output[name]=[]
        for query,_ in cases:
            result=model.complete(prompt,{"question":query})
            value=result.get("method")
            print(name,query,value,flush=True)
            output[name].append(value)
    return output


def evaluate(suggestions,model):
    for name,rows,cases in suites():
        with TemporaryDirectory() as folder:
            lib=Library(Path(folder)/"test.db")
            lib.vectorizer=model
            for ident,topic,text,method in rows:
                lib.create(dict(topic=topic,text=text,method=method,source_id=ident,subject="self",
                    occurred_on="2025-01-01",kind="experience"),OWNER)
            first=empty=extra=skipped=blocked=0
            assert len(cases)==len(suggestions[name])
            for (query,expected),hint in zip(cases,suggestions[name]):
                ids=[]
                if hint:
                    response=lib.recall(OWNER,dict(query=query,task="analogy",method=hint))
                    blocked+=int("recall_hint" in response)
                    ids=[r["source_id"] for r in response["evidence"]]
                else:
                    skipped+=1
                first+=int(expected is not None and ids[:1]==[expected])
                empty+=int(expected is None and not ids)
                extra+=sum(i!=expected for i in ids)
                if ids!=([expected] if expected else []):
                    print(query,hint,expected,ids)
            positives=sum(t is not None for _,t in cases)
            print(name,"top1",f"{first}/{positives}","empty",f"{empty}/{len(cases)-positives}",
                  "extra",extra,"no model hint",skipped,"conflict",blocked)


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("--model-url")
    p.add_argument("--cache",type=Path,required=True)
    p.add_argument("--embedding-dir",type=Path)
    args=p.parse_args()
    if args.model_url:
        args.cache.write_text(json.dumps(generate(LocalChat(args.model_url,"local")),ensure_ascii=False),encoding="utf8")
    else:
        evaluate(json.loads(args.cache.read_text(encoding="utf8")),LocalE5(args.embedding_dir) if args.embedding_dir else None)
