"""Check model-generated recall queries against raw fictional experiences."""
import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from personal_memory.api import make_server
from personal_memory.assistant import LocalChat, MemoryAssistant
from personal_memory.client import Client
from personal_memory.embeddings import LocalE5


CASES = [
    ("邻里工具", "几件共享工具借出去再也找不到最后经手人。有什么旧经验值得借鉴？",
     ("剧组设备", "旧剧组常找不到最后接手设备的人。后来交换相机时，用标签记录两个人和交接时间，能顺着记录找回一台相机。"),
     ("社区工具", "楼下邻居借过我电钻，第二天送回来了。")),
    ("药房盘点教学", "教新同事盘点时，他总为下一格去重新数前几格。以前做过什么可以帮他看出该保留哪部分结果？",
     ("车间计数", "给不同型号的零件计数时，我每拿出一件就把它对应的计数器加一；已经处理的零件放到另一边，汇总时不用逐件翻看。"),
     ("商店盘点", "我上次药品盘点只记了总盒数，货架标签重新打印了一份。")),
]


class TrackedClient(Client):
    def __init__(self, url, token):
        super().__init__(url, token)
        self.searches = []

    def request(self, method, path, body=None):
        result = super().request(method, path, body)
        if path == "/search":
            self.searches.append((body["query"], [row["id"] for row in result["evidence"]]))
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("embedding_dir", type=Path)
    parser.add_argument("--model-url", default="http://127.0.0.1:8080/v1")
    args = parser.parse_args()
    config = {str(i): {"user": str(i), "app": "notes", "role": "owner"} for i in range(len(CASES))}
    model = LocalChat(args.model_url, "local", os.environ.get("MEMORY_MODEL_TOKEN"))
    with TemporaryDirectory() as tmp, make_server(Path(tmp) / "test.sqlite", config, port=0,
                                                  semantic=LocalE5(args.embedding_dir)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for number, (topic, question, precedent, distractor) in enumerate(CASES):
                memory = TrackedClient(f"http://127.0.0.1:{server.server_port}", str(number))
                inserted = {}
                for label, (old_topic, quote) in (("target", precedent), ("distractor", distractor)):
                    row = memory.request("POST", "/memories", {
                        "source_id": f"{number}-{label}", "text": quote, "topic": old_topic,
                        "kind": "experience", "subject": "self", "occurred_on": "2026-12-08",
                    })
                    inserted[label] = row["id"]
                target_id = inserted["target"]
                app = MemoryAssistant(memory, model, topic, strategy="hybrid")
                output = app.ask(question)
                print(topic, flush=True)
                for query, ids in memory.searches:
                    print(f"  查询：{query}，包含旧经历={target_id in ids}", flush=True)
                print(f"  答复：{output['answer']}", flush=True)
                used = {row["id"] for row in output["sources"]}
                print(f"  引用了旧经历={target_id in used}；引用了干扰记录={inserted['distractor'] in used}", flush=True)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
