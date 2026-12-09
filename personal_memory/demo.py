"""Run two clients against a temporary database populated with fictional profiles."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from .api import make_server
from .client import Client


PROFILES = [
    ("高一初学者", "能逐个找到有序数组里的目标。还没学过取中间位置。", "先学会纸笔演示折半。",
     "周二、周四各20分钟，周日30分钟。", "周二只有纸笔，周日有电脑。"),
    ("高二竞赛生", "独立写对普通二分查找，找第一个重复值需要提示。", "理解为什么更新边界不会漏解。",
     "周一、周三、周五各35分钟，周六60分钟。", "先独立证明，再看参考代码。"),
    ("大一转专业学生", "会按顺序查找学号，第一次见折半。", "在实验课独立写出基础实现。",
     "周三、周五各25分钟，周日40分钟。", "周三只能用手机，周五和周日机房开放。"),
    ("大三学生", "空表那道上机题，我把程序跑崩了。", "面试时解释边界，用反例检查实现。",
     "周二、周四各30分钟，周日45分钟。", "每次上机保留一个能复现错误的测试。"),
]
REQUESTS = {
    "explain": "二分查找为什么能找到目标？",
    "plan": "下一周怎么练二分查找？",
}


def main():
    config = {f"{i}-{app}": {"app": app, "user": str(i), "role": role}
              for i in range(len(PROFILES)) for app, role in
              (("notes", "writer"), ("tutor", "reader"), ("owner", "owner"))}
    with TemporaryDirectory() as temp, make_server(Path(temp) / "demo.sqlite3", config, port=0) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_port}"
            for i, (label, *facts) in enumerate(PROFILES):
                notes = Client(base_url, f"{i}-notes")
                tutor = Client(base_url, f"{i}-tutor")
                owner = Client(base_url, f"{i}-owner")
                for kind, content in zip(("skill", "goal", "time", "constraint"), facts):
                    # Simulate a record that an upstream classifier failed to label.
                    stored_kind = "unclassified" if i == 3 and kind == "skill" else kind
                    notes.request("POST", "/memories", {
                        "source_id": kind, "topic": "二分查找", "text": content,
                        "subject": "self", "kind": stored_kind, "readers": ["tutor"],
                        "occurred_on": "2026-12-08",
                    })
                print(label)
                recalled = {}
                for task, query in REQUESTS.items():
                    evidence = tutor.request("POST", "/search", {"query": query, "task": task})["evidence"]
                    recalled[task] = {entry["source_id"]: entry for entry in evidence}
                    expected = {"skill", "goal"} if task == "explain" else {"skill", "goal", "time", "constraint"}
                    if recalled[task].keys() != expected:
                        raise RuntimeError(f"Unexpected evidence for {label}/{task}")
                    for entry in evidence:
                        print(f"  {task} / {entry['source_id']}: {entry['text']}")
                if i == 3:
                    skill = recalled["explain"]["skill"]
                    url = "/memories/" + skill["id"]
                    owner.request("PATCH", url, {
                        "version": skill["version"], "text": "空表已修好，目前卡在重复值边界。",
                    })
                    after = tutor.request("GET", url)
                    if after["text"] != "空表已修好，目前卡在重复值边界。":
                        raise RuntimeError("Correction did not reach the other client")
                    owner.request("DELETE", url, {"version": after["version"]})
                    remaining = tutor.request("POST", "/search", {"query": REQUESTS["explain"], "task": "explain"})
                    if any(entry["id"] == skill["id"] for entry in remaining["evidence"]):
                        raise RuntimeError("Deleted memory remained searchable")
            print("8 次检索均找齐预设来源，跨应用更正与删除验证通过。")
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
