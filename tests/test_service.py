import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from personal_memory.api import make_server


class MemoryServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "memory.sqlite3"
        self.clients = {
            "writer-token": {"app": "notes", "user": "test", "role": "writer"},
            "reader-token": {"app": "tutor", "user": "test", "role": "reader"},
            "owner-token": {"app": "owner", "user": "test", "role": "owner"},
            "other-token": {"app": "other", "user": "another", "role": "owner"},
        }
        self.start()

    def start(self):
        self.server = make_server(self.path, self.clients, port=0)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop, self.server, self.thread)

    @staticmethod
    def stop(server, thread):
        server.shutdown()
        server.server_close()
        thread.join()

    def request(self, method, path, body=None, token="owner-token"):
        request = Request(
            "http://127.0.0.1:" + str(self.server.server_port) + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            method=method,
        )
        try:
            with urlopen(request, timeout=5) as result:
                return result.status, json.load(result)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)

    def write(self, source="one", text="空表那道题把程序跑崩了", **changes):
        data = dict(source_id=source, text=text, subject="self", topic="二分查找",
                    readers=["tutor"], occurred_on="2026-12-08")
        data.update(changes)
        return self.request("POST", "/memories", data, token="writer-token")

    def search(self, query="二分查找为什么能找到目标？", task="explain", token="reader-token"):
        return self.request("POST", "/search", {"query": query, "task": task}, token=token)[1]["evidence"]

    def test_cross_app_retry_restart_correction_and_removal(self):
        status, record = self.write()
        self.assertEqual(status, 201)
        item_id = record["id"]
        self.assertEqual(self.write()[1]["id"], item_id)
        self.assertEqual(self.write(text="另一段原话")[0], 409)
        self.stop(self.server, self.thread)
        self.start()
        self.assertEqual(self.search()[0]["id"], item_id)
        path = "/memories/" + item_id
        status, revised = self.request("PATCH", path, {"version": 1, "text": "空表已经修好，重复值仍会漏掉"})
        self.assertEqual(status, 200)
        self.assertEqual(revised["version"], 2)
        self.assertEqual(self.request("PATCH", path, {"version": 1, "text": "过期修改"})[0], 409)
        self.assertEqual(self.search()[0]["text"], "空表已经修好，重复值仍会漏掉")
        self.assertEqual(self.request("DELETE", path, {"version": 2})[0], 200)
        self.assertEqual(self.search(), [])
        self.assertEqual(self.request("GET", path, token="reader-token")[0], 404)
        self.assertEqual(self.write()[0], 409)

    def test_visibility_and_write_permissions(self):
        _, record = self.write()
        path = "/memories/" + record["id"]
        self.assertEqual(self.request("GET", path, token="other-token")[0], 404)
        self.assertEqual(self.request("GET", path, token="invalid")[0], 401)
        self.assertEqual(self.request("POST", "/memories", {}, token="reader-token")[0], 403)
        self.assertEqual(self.request("PATCH", path, {"version": 1, "readers": []})[0], 200)
        self.assertEqual(self.search(), [])
        self.assertEqual(self.request("GET", path, token="reader-token")[0], 404)
        self.assertEqual(self.request("GET", path, token="writer-token")[0], 200)

    def test_explanation_and_plan_retrieve_evidence_with_source(self):
        _, basis = self.write()
        _, goal = self.write("goal", "这周想用反例检查边界选择", kind="goal")
        _, time = self.write("time", "周三只有25分钟", kind="time")
        _, device = self.write("device", "周三只能用手机", kind="constraint")
        self.write("friend", "室友能独立证明二分查找", subject="other", kind="skill")
        self.write("assistant", "建议明天做完二分查找", subject="assistant")
        self.write("tea", "最近喜欢无糖茶", topic="茶", kind="preference")
        self.write("wrong", "昨天独立推导完成", topic="排列组合", kind="skill")
        explain = self.search()
        self.assertEqual({row["id"] for row in explain}, {basis["id"], goal["id"]})
        self.assertEqual({row["id"] for row in self.search("下周怎么练二分查找？", "plan")},
                         {basis["id"], goal["id"], time["id"], device["id"]})
        evidence = next(row for row in explain if row["id"] == basis["id"])
        self.assertEqual(evidence["source_id"], "one")
        self.assertEqual(evidence["kind"], "unclassified")
        self.assertIn("原文", evidence["reason"])
        self.assertEqual(self.search("今天去哪里吃饭？", "general"), [])

    def test_validation_expiry_and_list(self):
        self.assertEqual(self.write(readers=["other"])[0], 400)
        self.assertEqual(self.write(occurred_on="12-08-2026")[0], 400)
        self.assertEqual(self.write(valid_until="2026-01-01")[0], 400)
        self.assertEqual(self.request("POST", "/search", {"query": "二分查找", "task": []})[0], 400)
        self.assertEqual(self.request("POST", "/search", {"query": "二分查找", "limit": True})[0], 400)
        self.assertEqual(self.write("expired", occurred_on="2000-01-01", valid_until="2000-01-02")[0], 201)
        self.assertEqual(self.search(), [])
        self.assertEqual(len(self.request("GET", "/memories")[1]["memories"]), 1)
        self.assertEqual(self.request("GET", "/memories", token="reader-token")[0], 403)

    def test_explicit_topic_prevents_unrelated_evidence_and_unknowns_are_a_fallback(self):
        _, skill = self.write("known", "上周独立写对", kind="skill")
        _, goal = self.write("goal", "这周想明确边界", kind="goal")
        self.write("noise", "二分查找聚餐选址", topic="聚餐", kind="goal")
        self.write("unknown", "记了几个边界情况")
        status, payload = self.request("POST", "/search",
                                       {"query": "这一步为什么？", "topic": "二分查找", "task": "explain"},
                                       token="reader-token")
        self.assertEqual(status, 200)
        self.assertEqual({row["id"] for row in payload["evidence"]}, {skill["id"], goal["id"]})
        self.assertEqual(self.request("POST", "/search", {"query": "二分查找", "unknown": 1})[0], 400)

    def test_missing_speaker_is_rejected(self):
        data = {"source_id": "missing-speaker", "text": "做完了", "occurred_on": "2026-12-08", "topic": "二分查找"}
        self.assertEqual(self.request("POST", "/memories", data, token="writer-token")[0], 400)

    def test_owner_can_correct_memory_after_shared_app_is_removed(self):
        _, record = self.write()
        self.stop(self.server, self.thread)
        del self.clients["reader-token"]
        self.start()
        path = "/memories/" + record["id"]
        status, updated = self.request("PATCH", path, {"version": 1, "text": "后来重新做对了"})
        self.assertEqual(status, 200)
        self.assertEqual(updated["readers"], [])
