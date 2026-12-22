"""Supplementary transfer audit. Includes wording outside the method vocabulary."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
from personal_memory.workspace import Library, OWNER
from personal_memory.embeddings import LocalE5

DATA=[
 ("校报排版","先用两张样张给编辑看，改好再印三百份。","小范围试做，收反馈后扩大生产"),
 ("篮球训练","先练运球再练接球，最后专门练两项之间的连接。","拆分技能后练习衔接"),
 ("服装清单","发放贴纸前以学号清理重复登记的人。","按唯一编号去重"),
 ("换手机","先存一份通讯录，导错时可还原。","备份原数据以便恢复"),
 ("话剧排期","从开演时间往前排练。","按结束时间倒排各阶段进度"),
 ("维修","换一条线看信号，其他设备都不动。","一次只改变一个参数，保持其他条件不变"),
 ("图书馆","轮流检查一半书架，直到找到放错的书。","二分缩小搜索范围"),
 ("料理","将两人记的用料表逐项比较。","交叉核对两份原始数据"),
 ("演出服","布料颜色配错，直接全部裁了，只能返工。","直接全量生产"),
 ("新手机","比较了三款处理器，记下价格。","按预算筛选设备"),
 ("排期","课表有半天空档。","预留个人时间"),
 ("通讯录","换了新的手机号码。","修改联系方式")
]
CASES=[
 ("我想把家里一千多张照片都洗出来，怎么减少返工？","先做一小批测试，确认后批量执行",0),
 ("练习连贯的舞蹈动作，分开会，一起跳就不行。","分段练习，再练组合",1),
 ("会议签到一人扫码多次，怎么只算一个人？","依据唯一标识合并重复条目",2),
 ("准备重新装软件，怕原本的设置丢了。","先留副本，需要时回滚",3),
 ("周五晚上必须交片，怎样往前排每天的工作？","从交付目标向前倒推",4),
 ("无线耳机断断续续，可能和距离、房间、手机有关。","每轮固定其他条件只调一个变量",5),
 ("怎么从几百个版本里快速定位第一次出错的版本？","每次排除一半区间",6),
 ("采购表与送货单金额对不上。","将两个来源逐条比对",7),
 ("排期怎么导出成 PDF？","把日历导出成 PDF",None),
 ("通讯录如何绑定头像？","选择图片裁剪为头像",None),
 ("舞蹈后怎么放松肩部？","肩部拉伸放松",None),
 ("游戏里的稀有卡怎么获取？","根据掉落率选择副本",None),
 ("怎么训练猫在饭前握手？","正向反馈塑造习惯",None),
 ("二分之一用英语怎么读？","用英语朗读分数",None)
]

def run():
    with TemporaryDirectory() as folder:
        lib=Library(Path(folder)/"case.db")
        if len(sys.argv)>1:
            lib.vectorizer=LocalE5(Path(sys.argv[1]))
        for i,(topic,text,method) in enumerate(DATA):
            lib.create(dict(topic=topic,text=text,method=method,kind="experience",subject="self",
                       source_id=str(i),occurred_on="2025-01-01"),OWNER)
        for mode in ["general","analogy"]:
            first=empty=top3=0
            for q,method,target in CASES:
                config=dict(query=q,task=mode)
                if mode=="analogy":
                    config["method"]=method
                ids=[int(r["source_id"]) for r in lib.recall(OWNER,config)["evidence"]]
                if target is None:
                    empty+=int(not ids)
                else:
                    first+=int(ids[:1]==[target])
                    top3+=int(target in ids[:3])
                if ids[:1]!=([] if target is None else [target]):
                    print(q,ids[:3])
            print(mode,"first",first,"/8 top3",top3,"/8 empty",empty,"/6")

if __name__=="__main__":
    run()
