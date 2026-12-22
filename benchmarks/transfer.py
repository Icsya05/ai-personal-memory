"""Replayable synthetic transfer cases. No user records or remote model calls."""
from tempfile import TemporaryDirectory
from pathlib import Path
from argparse import ArgumentParser
from time import perf_counter
from statistics import median
from personal_memory.workspace import Library, OWNER
from personal_memory.embeddings import LocalE5

# Each query uses a different setting. Competing rows match the surface topic.
EXAMPLES = [
    ("山路标记","逐个检查拐点，处理完丢弃，只保留局部结果","清点传送带上的包裹","逐项读入，不保留原始数据"),
    ("戏服定做","小批试行，调整后再扩大范围","更新一百台打印机","先试点，再分批推广"),
    ("野外讲解","断网就切换到提前保存的离线副本","航班上看资料","网络不可用时改用备用方案"),
    ("园艺实验","每轮只改变一个变量，控制其余条件不变","咖啡怎么越调越苦","固定其他因素，一次只调一个参数"),
    ("借阅室","登记每次领取人，沿交接链追溯","布展时谁拿走了摄像机","记录签收，追查最后经手人"),
    ("财务结算","保存历史汇总，只补差量以免重复计算","实时统计短视频播放量","增量更新，避免全量计算"),
    ("歌曲排练","分段练习，再练衔接","主持人串场","先拆分步骤，再练过渡"),
    ("跨城搬家","先确认场地限制再投入搬运费用","办露天展览","先核对许可和规则再施工"),
    ("社区值班","提前明确负责人和截止时间，到期检查进度","组队翻译手册","分配责任人，约定期限"),
    ("文件整理","按唯一编号去重，重复项只保留一次","报名表重复提交","以唯一标识合并重复记录"),
]
NEGATIVES = ["设备表面划痕处理","更换手机电池","水彩颜料防潮","区分借方和贷方","如何做冷萃","延长记忆间隔复习","增加低音音量","测量楼层高度"]
def samples():
    for n,(topic,method,q,_) in enumerate(EXAMPLES):
        yield str(n),topic,topic+"的经历",method
        yield "noise"+str(n),q,"当时讨论过"+q,"记录物品的外观颜色和名称"

def run(folder,model=None):
    lib=Library(folder/"transfer.db")
    lib.vectorizer=model
    for source,topic,text,method in samples():
        lib.create(dict(source_id=source,topic=topic,text=text,method=method,occurred_on="2025-04-01",
                        kind="experience",subject="self"),OWNER)
    for mode in ["method","analogy"]:
        first=found=empty=0
        elapsed=[]
        for n,(_,_,query,cue) in enumerate(EXAMPLES+[("","",q,q) for q in NEGATIVES]):
            data=dict(query=cue,search_field="method") if mode=="method" else dict(query=query,task="analogy",method=cue)
            t=perf_counter()
            hits=lib.recall(OWNER,data)["evidence"]
            elapsed.append(1000*(perf_counter()-t))
            ids=[r["source_id"] for r in hits]
            if n<len(EXAMPLES):
                first+=int(ids[:1]==[str(n)])
                found+=int(str(n) in ids[:3])
            else:
                empty+=int(not ids)
            if (n<len(EXAMPLES) and ids[:1]!=[str(n)]) or (n>=len(EXAMPLES) and ids):
                print(query,ids)
        print(mode, "top1",first,"top3",found,"/",len(EXAMPLES),"empty",empty,"/",len(NEGATIVES),"median ms",round(median(elapsed),2))

if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--model",type=Path)
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        run(Path(tmp),LocalE5(args.model) if args.model else None)
