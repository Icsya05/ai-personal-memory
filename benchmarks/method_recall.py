"""Compare cross-context recall on a fixed synthetic set with plausible distractors."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from personal_memory.api import make_server
from personal_memory.client import Client
from personal_memory.embeddings import LocalE5


RECORDS = [
    ("camera", "剧场借用", "一支麦克风总在排练间失踪。后来每次交接都让两人在登记表上写下名字和时间，第二天就查到了最后经手人。",
     "逐次登记物品的交出者、接收者和时间，沿交接链追溯去向。"),
    ("qr_label", "维修店共享工具", "我给每件共享钻头贴了醒目的编号，拿错型号的次数少了。之前丢过一盒，还是没查出在哪。",
     "按物品贴不同的可见编号，降低拿错相似物件的概率。"),
    ("drawer", "维修店盘点", "闭店前把工具都放回带轮廓的抽屉，一眼就能看出少了哪把扳手。",
     "固定收纳位置并标出物品轮廓，快速识别缺件。"),
    ("offline", "博物馆讲解", "地下一层连不上云盘，我提前把图片和字幕下载到展机。断网时切换到本地文件，第二组讲解照常完成。",
     "预存可离线使用的替代材料，主通道中断时切换并完成主要任务。"),
    ("stream_bitrate", "直播排课", "网课直播画面时常卡顿。我把画质降了一档，就能继续讲，但断网时仍会失去画面。",
     "带宽不足时降低画质来减少传输量。"),
    ("stream_rehearsal", "网课彩排", "直播前我试了一回麦克风和背景音乐，修好了声音忽大忽小的问题。",
     "正式开始前彩排并调节各路声音的音量。"),
    ("streaming_totals", "爱心义卖", "捐来的手套一筐接一筐，我拿起一副就给对应尺码的格子加一笔。收完直接知道各码有多少。",
     "逐项读取时立即累加对应类别的计数，一次处理完，无须保留原始项目。"),
    ("letters_sort", "日志统计", "统计日志里的字母时，我先把所有字母复制进表格，排序后数每一段有多少。小文件上结果正确。",
     "保留全部项并按类别排序，再逐段统计每个类别的数量。"),
    ("letters_sample", "日志抽检", "我只抽第一屏日志，看看字母和数字各有哪些，没去数完整个文件。",
     "抽样浏览小部分内容，快速判断可能出现的类型。"),
    ("isolate", "植物补光", "两盘幼苗状态不同。我让水量和土壤一样，只调整补光时间，第二轮就发现是光照太短。",
     "控制其余条件不变，每轮只改变一个变量来定位原因。"),
    ("baking_template", "家庭烘焙", "我把饼干常用的温度和配料抄到一张卡片里，以后照着做比较省时间。",
     "把配方所需材料与标准步骤整理成重复使用的模板。"),
    ("baking_compare", "饼干试做", "这回同时换了面粉、烤盘和温度，饼干更脆了，但我也搞不清是哪一项起作用。",
     "一次更换多个设置快速尝试一个新组合。"),
    ("pilot", "合唱团服装", "我先拿两套给两个人试穿，发现袖口会卡。改好纸样以后才做齐三十套，省了整批返工。",
     "先挑少量有代表性的对象试行，修正问题后再扩大到全部。"),
    ("import_checklist", "视频整理", "开始迁移相册前，我列了文件夹清单。它提醒我最后把截图目录也导入了。",
     "在执行前列出所有要处理的部分，按清单检查遗漏。"),
    ("import_night", "照片导入", "一次导两万张照片挺慢，我把全量导入任务留到半夜跑，第二天不影响用电脑。",
     "将长时间的大批量任务移到闲时执行。"),
    ("segments", "外语播客", "整段跟读总在换句时掉拍。我先各听几遍难的两小段，分开读顺后再连起来，终于跟上原速。",
     "把难流程拆成可独立练习的片段，稳定每段，再练组合与衔接。"),
    ("skate_video", "滑板练习", "练转弯时我用手机录了视频，发现身体一直偏向一边；看录像有助于看见动作。",
     "录像回放以定位自己做动作时不容易察觉的姿势。"),
    ("skate_gear", "滑板用品", "我把轮子换软以后在粗糙地面滑得稳一点，但转弯那几个动作还是接不上。",
     "按练习场地的表面状况更换合适的器材。"),
    ("local_cache", "社区跑团", "每周都要重算所有历史接力的总里程。我留了一张到上月底的合计表，此后每次只往上加新活动。",
     "保存之前计算得到的汇总，用后续新增数据做增量更新，避免重复计算。"),
    ("dashboard_format", "工单统计", "我给工单看板换了更紧凑的表格布局，数字更容易扫一眼。生成看板的速度没变。",
     "用紧凑排版改善汇总数据显示。"),
    ("dashboard_workers", "工单看板", "加两台机器以后可以同时跑两个工单报表，单个报表还是每次全量计算。",
     "用多个工作进程并发执行独立的报表任务。"),
    ("assumptions", "小区海报", "起初直接找人画整套海报，做完才发现物业不让张贴。第二次先把张贴规则和尺寸问清楚，再出整套稿。",
     "先确认可能使整个方案无法实施的前提和外部规则，再投入大量制作。"),
    ("booth_sign", "周末摆摊", "摊位前人走得快，我把商品名和价格换成大字，路人更快看清了。",
     "简化展示信息并放大关键文字，让路人快速读懂。"),
    ("booth_sample", "周末集市", "我把四种系法都演示了一遍，最后用投票选出了大家喜欢的方式。",
     "展示多个备选方案，用简短反馈选择更受欢迎的一项。"),
]


# Each case names a supporting record before scoring. None means no record has the method.
CASES = [
    ("工具追踪", "维修店里共享的扳手找不到了，怎么定位最后拿过它的人？",
     "想找一种保留交接责任和时间、能追查最后经手人的办法。", "camera"),
    ("线上活动中断", "我主持线上读书会，担心直播连不上，还想让参与者继续看完本节材料。",
     "外部连接掉线前准备备用交付方式，主路径不可用时继续完成主要内容。", "offline"),
    ("流式计数", "日志很大，想知道各字母出现的总次数，但内存装不下所有字符。",
     "一次走过输入，一个元素到来就更新该类别的汇总，随后舍弃它。", "streaming_totals"),
    ("隔离变量", "我这周做的饼干忽然不脆，烤盘、温度、面粉都变过，怎么找到原因？",
     "逐轮改变一项，同时保持其他因素一致，从不同结果确认哪个因素导致变化。", "isolate"),
    ("小批试行", "我要把几年的相册迁到新格式，怕全部转换后才发现不兼容。",
     "先用有代表性的一小批跑完并纠正，再大规模推广。", "pilot"),
    ("拆分练习", "滑板的几个连续动作单个还行，连在一起总掉节奏。有没有适合我的旧练法？",
     "把复杂步骤分段练牢，随后专门练习段落间过渡，最后串起来。", "segments"),
    ("增量更新", "工单看板每次只多几条，但每次都重新计算几年历史，怎样省掉这部分工作？",
     "把以前的计算结果留起来，新数据到来只补算差量。", "local_cache"),
    ("确认前提", "我要在周末集市做展示架，想避免做完一整套才发现不能带进场。",
     "先验证外部规则和必要前提是否允许实施，再投入高成本工作。", "assumptions"),
    ("未知用例：材质", "要挑能防滑的展示台橡胶垫，我以前是用什么办法比较不同厚度的材料？",
     "比较不同厚度的垫料，在同样表面实测防滑效果。", None),
    ("未知用例：容灾", "跑团要恢复误覆盖的接力表，记忆里有没有按时间点恢复旧数据的经验？",
     "用保留的历史快照恢复到指定时间点，验证恢复后的版本。", None),
    ("未知用例：听力", "学外语时怎么用有提示的逐步延长间隔来记住词义，我做过吗？",
     "在越来越长的间隔内主动提取旧词义，用一个提示检验是否能回想。", None),
]


def report(name, rankings):
    positive = [(needed, ids) for needed, ids in rankings if needed is not None]
    negative = [ids for needed, ids in rankings if needed is None]
    first = sum(ids[:1] == [needed] for needed, ids in positive)
    top_three = sum(needed in ids for needed, ids in positive)
    print(f"{name}: 第一名 {first}/{len(positive)}，前三名 {top_three}/{len(positive)}，"
          f"查询为空 {sum(not ids for ids in negative)}/{len(negative)}")


def run(model):
    clients = {role: {"app": role, "user": "synthetic", "role": role} for role in ("writer", "reader")}
    with TemporaryDirectory() as directory, make_server(Path(directory) / "memories.sqlite3", clients,
                                                       port=0, semantic=model) as server:
        background = Thread(target=server.serve_forever, daemon=True)
        background.start()
        endpoint = f"http://127.0.0.1:{server.server_port}"
        writer, reader = Client(endpoint, "writer"), Client(endpoint, "reader")
        try:
            for source, topic, text, method in RECORDS:
                writer.request("POST", "/memories", {"source_id": source, "topic": topic, "text": text,
                               "method": method, "subject": "self", "kind": "experience", "readers": ["reader"],
                               "occurred_on": "2026-12-08"})
            for name, use_rewrite, field in (("原问题查原文", False, "text"), ("改写后查原文", True, "text"),
                                              ("原问题查做法", False, "method"), ("改写后查做法", True, "method")):
                rankings = []
                for case, query, rewrite, needed in CASES:
                    response = reader.request("POST", "/search", {"query": rewrite if use_rewrite else query,
                                              "strategy": "semantic", "search_field": field, "limit": 3})
                    ids = [row["source_id"] for row in response["evidence"]]
                    rankings.append((needed, ids))
                    print(f"  {case}: {ids or '空'}，预期 {needed or '空'}")
                report(name, rankings)
        finally:
            server.shutdown()
            background.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("embedding_dir", type=Path)
    args = parser.parse_args()
    run(LocalE5(args.embedding_dir))


if __name__ == "__main__":
    main()
