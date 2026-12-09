from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from personal_memory.api import make_server
from personal_memory.store import Store


class MemoryServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "memory.sqlite3"
        self.clients = {
            "writer-token": {"app": "notes", "user": "test", "role": "writer"},
            "second-writer-token": {"app": "planner", "user": "test", "role": "writer"},
            "reader-token": {"app": "tutor", "user": "test", "role": "reader"},
            "owner-token": {"app": "owner", "user": "test", "role": "owner"},
            "other-token": {"app": "other", "user": "another", "role": "owner"},
        }
        self.start()

    def start(self, semantic=None):
        self.server = make_server(self.path, self.clients, port=0, semantic=semantic)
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

    def test_invalid_write_reports_field_for_client_to_correct_and_retry(self):
        raw = "房东说账单大概到月底，没给具体日期。"
        data = {"source_id": "ambiguous-source", "text": raw, "topic": "电费", "subject": "self",
                "readers": ["tutor"]}
        cases = (
            ({}, "required_field", ["occurred_on"]),
            ({"occurred_on": "上个月"}, "invalid_date", ["occurred_on"]),
            ({"occurred_on": "2026-12-09", "valid_until": "2026-12-08"},
             "invalid_range", ["occurred_on", "valid_until"]),
            ({"occurred_on": "2026-12-09", "fact_key": "缴费日期"}, "invalid_value", ["fact_key"]),
        )
        for changes, code, fields in cases:
            with self.subTest(code=code):
                status, result = self.request("POST", "/memories", {**data, **changes}, token="writer-token")
                self.assertEqual(status, 400)
                self.assertEqual(result["issue"], {"code": code, "fields": fields})
                self.assertNotIn(raw, json.dumps(result, ensure_ascii=False))

        status, saved = self.request("POST", "/memories", {**data, "occurred_on": "2026-12-09"},
                                     token="writer-token")
        self.assertEqual(status, 201)
        self.assertEqual(saved["text"], raw)
        self.assertEqual(saved["kind"], "unclassified")
        _, found = self.request("POST", "/search", {"query": "电费账单说了什么？", "topic_id": saved["topic_id"]},
                                token="reader-token")
        self.assertEqual(set(found), {"evidence"})
        self.assertEqual(found["evidence"][0]["text"], raw)
        _, report = self.request("POST", "/coverage", {"topic_id": saved["topic_id"],
                                                       "required_facts": ["electricity.paid_until"]},
                                 token="reader-token")
        self.assertEqual(report["requirements"][0]["status"], "missing")
        self.assertEqual(set(report), {"complete", "requirements"})

    def test_invalid_read_reports_query_fields_to_the_caller(self):
        cases = (("/search", {"task": "plan"}, "required_field", ["query"]),
                 ("/coverage", {"topic": "电费", "required_facts": ["日期"]},
                  "invalid_value", ["required_facts"]),
                 ("/search", {"topic": "电费", "topic_id": "abc", "query": "账单"},
                  "conflicting_fields", ["topic", "topic_id"]))
        for path, body, code, fields in cases:
            with self.subTest(path=path, code=code):
                status, result = self.request("POST", path, body, token="reader-token")
                self.assertEqual(status, 400)
                self.assertEqual(result["issue"], {"code": code, "fields": fields})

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

    def test_semantic_search_respects_visibility_and_expiry(self):
        _, target = self.write("offline", "现场掉线，靠手提电脑预存的展品撑完路演。",
                               topic="客户活动", kind="experience")
        self.write("private", "不该送去向量模型的私密资料", readers=[])
        self.write("third-party", "室友的私事", subject="other")
        self.write("expired", "旧设定", occurred_on="2000-01-01", valid_until="2000-01-02")
        body = {"query": "明天去外面做产品展示，要提前准备什么？", "strategy": "hybrid"}
        no_model, _ = self.request("POST", "/search", body, token="reader-token")
        self.assertEqual(no_model, 503)
        self.stop(self.server, self.thread)
        observed = []

        def scorer(query, passages):
            observed.extend(passages)
            return [.95] * len(passages)

        self.server = make_server(self.path, self.clients, port=0, semantic=scorer)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop, self.server, self.thread)
        status, payload = self.request("POST", "/search", body, token="reader-token")
        self.assertEqual(status, 200)
        self.assertEqual([entry["id"] for entry in payload["evidence"]], [target["id"]])
        self.assertEqual(len(observed), 1)
        self.assertIn("现场掉线", observed[0])
        self.assertIn("向量", payload["evidence"][0]["reason"])
        self.assertEqual(self.request("POST", "/search", {**body, "topic": "其他"}, token="reader-token")[1]["evidence"], [])

    def test_method_search_uses_annotation_without_changing_source_search(self):
        method = "分批试行并收集反馈，再推广到全部。"
        _, old = self.write("pilot", "戏服先给两个人试穿，改好袖口才做齐三十套。", topic="戏服", method=method)
        _, decoy = self.write("decoy", "会议里提到分批试行和收集反馈，但最后只排了仓库的照明。",
                              topic="仓库", method="先布置照明再盘货。")
        self.write("private-method", "只留在本人库里。", method=method, readers=[])
        self.write("expired-method", "旧流程。", method=method, occurred_on="2000-01-01", valid_until="2000-01-02")
        self.write("other-method", "同事说的做法。", method=method, subject="other")
        body = {"query": "分批试行，收集反馈"}
        _, raw = self.request("POST", "/search", body, token="reader-token")
        self.assertEqual([row["id"] for row in raw["evidence"]], [decoy["id"]])
        body["search_field"] = "method"
        status, result = self.request("POST", "/search", body, token="reader-token")
        self.assertEqual(status, 200)
        self.assertEqual([row["id"] for row in result["evidence"]], [old["id"]])
        self.assertEqual((result["evidence"][0]["text"], result["evidence"][0]["method"]), (old["text"], method))
        _, wrong_topic = self.request("POST", "/search", {**body, "topic_id": decoy["topic_id"]}, token="reader-token")
        self.assertEqual(wrong_topic["evidence"], [])
        self.assertEqual(self.write("pilot", old["text"], topic="戏服", method=method)[0], 200)
        self.assertEqual(self.write("pilot", old["text"], topic="戏服", method="试做一批"), (200, old))
        self.assertEqual(self.write("pilot", "正文被更换了。", topic="戏服", method=method)[0], 409)
        _, edited = self.request("PATCH", "/memories/" + old["id"], {"version": 1, "text": "新版是直接做全套。"})
        self.assertIsNone(edited.get("method"))
        self.assertEqual(self.request("POST", "/search", body, token="reader-token")[1]["evidence"], [])

    def test_method_keyword_search_accepts_a_single_term(self):
        _, saved = self.write("short-method", "店铺先在单个柜台验证流程。", method="试点")
        body = {"query": "试点", "search_field": "method"}
        _, found = self.request("POST", "/search", body, token="reader-token")
        self.assertEqual([row["id"] for row in found["evidence"]], [saved["id"]])

    def test_method_vector_can_match_a_separate_representation(self):
        import struct

        class Embedding:
            database_id = "method-test"

            def embed_passage(self, text):
                return struct.pack("<2f", 1, 0) if text == "主路径中断时切换备用途径" else struct.pack("<2f", 0, 1)

            def embed_query(self, query):
                return struct.pack("<2f", 1, 0)

        _, old = self.write("method-before-embedding", "地下一层改播预先下载的字幕。", topic="展览",
                            method="主路径中断时切换备用途径")
        self.stop(self.server, self.thread)
        self.start_with_embedding(Embedding())
        for strategy in ("semantic", "hybrid"):
            body = {"query": "临时掉线如何继续", "strategy": strategy, "search_field": "method"}
            status, found = self.request("POST", "/search", body, token="reader-token")
            self.assertEqual(status, 200)
            self.assertEqual([row["id"] for row in found["evidence"]], [old["id"]])
        self.request("PATCH", "/memories/" + old["id"], {"version": 1, "method": "先调节音量"})
        self.assertEqual(self.request("POST", "/search", body, token="reader-token")[1]["evidence"], [])

    def check_coverage(self, topic, token="reader-token", **needs):
        return self.request("POST", "/coverage", {"topic": topic, **needs}, token=token)

    def test_fact_requires_exact_label_and_respects_scope(self):
        self.write("discussion", "只讨论过这套房的电费", topic="自住房")
        self.write("friend", "室友家电费已经交到月底", topic="自住房",
                   subject="other", fact_key="electricity.paid_until")
        self.write("private", "只留本人可见的电费缴费日期", topic="自住房",
                   readers=[], fact_key="electricity.paid_until")
        self.write("wrong-topic", "另一套房交到七月", topic="父母家",
                   fact_key="electricity.paid_until")
        self.write("old", "以前的账单日期", topic="自住房", occurred_on="2000-01-01",
                   valid_until="2000-01-02", fact_key="electricity.paid_until")
        need = {"required_facts": ["electricity.paid_until"]}
        status, report = self.check_coverage("自住房", **need)
        self.assertEqual(status, 200)
        self.assertTrue(all(entry["status"] == "missing" for entry in report["requirements"]))
        self.assertFalse(report["complete"])
        self.assertFalse(report["requirements"][0]["evidence"])

        status, row = self.write("current", "电费预缴到六月三十日", topic="自住房",
                                 fact_key="electricity.paid_until")
        self.assertEqual(status, 201)
        report = self.check_coverage("自住房", **need)[1]
        self.assertTrue(report["complete"])
        self.assertEqual(report["requirements"][0]["evidence"][0]["id"], row["id"])
        self.assertEqual(report["requirements"][0]["status"], "available")

        _, alternative = self.write("next-date", "电费预缴到六月二十日", topic="自住房",
                                    fact_key="electricity.paid_until")
        report = self.check_coverage("自住房", **need)[1]
        self.assertEqual(report["requirements"][0]["status"], "ambiguous")
        self.assertFalse(report["complete"])
        self.assertEqual(self.request("DELETE", "/memories/" + alternative["id"], {"version": 1})[0], 200)
        self.assertTrue(self.check_coverage("自住房", **need)[1]["complete"])
        self.assertEqual(self.request("PATCH", "/memories/" + row["id"], {"version": 1, "fact_key": None})[0], 200)
        self.assertFalse(self.check_coverage("自住房", **need)[1]["complete"])

    def test_plan_checks_each_requested_kind(self):
        self.write("goal", "独立写出能用的交接清单", topic="社区值班", kind="goal")
        needs = {"required_kinds": ["goal", "time"]}
        expected = ["available", "missing"]
        report = self.check_coverage("社区值班", **needs)[1]
        self.assertEqual([row["status"] for row in report["requirements"]], expected)
        self.assertFalse(report["complete"])
        self.write("times", "周二与周四各十五分钟", topic="社区值班", kind="time")
        report = self.check_coverage("社区值班", **needs)[1]
        self.assertEqual([row["status"] for row in report["requirements"]], ["available", "available"])
        self.assertTrue(report["complete"])
        self.assertEqual(self.check_coverage("社区值班", required_kinds=["time", "time"])[0], 400)
        self.assertEqual(self.check_coverage("社区值班", required_facts=["?"])[0], 400)
        self.assertEqual(self.check_coverage("社区值班")[0], 400)

    def test_explicit_replacement_keeps_history_with_only_new_evidence_active(self):
        fact = {"topic": "家庭账单", "fact_key": "electricity.paid_until"}
        _, original = self.write("original", "账单原先交到六月底。", **fact)
        replaces = {"id": original["id"], "version": original["version"]}
        status, updated = self.write("update", "账单现在交到七月底。", replaces=replaces, **fact)
        self.assertEqual(status, 201)
        self.assertEqual(self.write("update", "账单现在交到七月底。", replaces=replaces, **fact), (200, updated))

        needs = {"required_facts": [fact["fact_key"]]}
        report = self.check_coverage(fact["topic"], **needs)[1]
        self.assertTrue(report["complete"])
        self.assertEqual([row["id"] for row in report["requirements"][0]["evidence"]], [updated["id"]])
        self.assertEqual([row["id"] for row in self.search("家庭账单", "general")], [updated["id"]])

        self.stop(self.server, self.thread)
        self.start(semantic=lambda query, passages: [1.0] * len(passages))
        for strategy in ("semantic", "hybrid"):
            _, found = self.request("POST", "/search", {"query": "家庭账单", "strategy": strategy},
                                    token="reader-token")
            self.assertEqual([row["id"] for row in found["evidence"]], [updated["id"]])

        path = "/memories/" + original["id"]
        status, history = self.request("GET", path, token="reader-token")
        self.assertEqual(status, 200)
        self.assertEqual(history["text"], original["text"])
        self.assertTrue(history["superseded"])
        self.assertEqual(self.request("PATCH", path, {"version": 1, "text": "旧版本修改"})[0], 409)

        self.assertEqual(self.request("DELETE", "/memories/" + updated["id"], {"version": 1})[0], 200)
        self.assertFalse(self.check_coverage(fact["topic"], **needs)[1]["complete"])
        self.assertEqual(self.write("new-attempt", "拿旧版再写一次。", replaces=replaces, **fact)[0], 409)

    def test_replacement_checks_authority_version_and_subject_of_the_fact(self):
        fact = {"topic": "家庭账单", "fact_key": "electricity.paid_until"}
        _, original = self.write("owned", "原先交到六月底。", **fact)
        replaces = {"id": original["id"], "version": original["version"]}
        data = {**fact, "replaces": replaces, "subject": "self", "source_id": "update",
                "text": "现在交到七月底。", "occurred_on": "2026-12-09"}
        for token in ("second-writer-token", "other-token"):
            self.assertEqual(self.request("POST", "/memories", data, token=token)[0], 404)
        for changes in ({"topic": "另一个住址"}, {"fact_key": "water.paid_until"}, {"subject": "other"}):
            self.assertEqual(self.request("POST", "/memories", {**data, **changes}, token="writer-token")[0], 400)
        status, invalid = self.request("POST", "/memories",
                                       {**data, "occurred_on": "2000-01-01", "valid_until": "2000-02-01"},
                                       token="writer-token")
        self.assertEqual(status, 400)
        self.assertEqual(invalid["issue"], {"code": "invalid_range", "fields": ["valid_until"]})
        self.assertEqual(self.request("PATCH", "/memories/" + original["id"],
                                      {"version": 1, "text": "六月底是旧账单。"})[0], 200)
        self.assertEqual(self.request("POST", "/memories", data, token="writer-token")[0], 409)
        self.assertEqual(len(self.request("GET", "/memories")[1]["memories"]), 1)

    def test_replacement_visibility_uses_the_new_records_sharing_permissions(self):
        fact = {"topic": "汇报安排", "fact_key": "presentation.venue"}
        _, original = self.write("old", "汇报先定在东厅。", **fact)
        payload = {**fact, "source_id": "new", "text": "汇报改到西厅。", "subject": "self",
                   "occurred_on": "2026-12-09", "replaces": {"id": original["id"], "version": 1}}
        status, updated = self.request("POST", "/memories", payload)
        self.assertEqual(status, 201)
        self.assertFalse(self.check_coverage(fact["topic"], required_facts=[fact["fact_key"]])[1]["complete"])
        self.assertEqual(self.request("GET", "/memories/" + updated["id"], token="reader-token")[0], 404)
        status, history = self.request("GET", "/memories/" + original["id"], token="reader-token")
        self.assertEqual(status, 200)
        self.assertTrue(history["superseded"])
        self.assertNotIn(updated["id"], json.dumps(history))

    def test_replacement_rolls_back_with_a_failed_write(self):
        fact = {"topic": "通勤", "fact_key": "commute.preferred_station"}
        _, original = self.write("original", "我从东门站出发。", **fact)
        replaces = {"id": original["id"], "version": original["version"]}
        with patch("personal_memory.store.index.update_vector", side_effect=ValueError("write failed")):
            self.assertEqual(self.write("next", "改从西门站出发。", replaces=replaces, **fact)[0], 400)
        self.assertEqual(self.request("GET", "/memories/" + original["id"])[1], original)
        self.assertEqual(self.write("next", "改从西门站出发。", replaces=replaces, **fact)[0], 201)

    def test_only_one_concurrent_write_can_replace_the_same_version(self):
        fact = {"topic": "通勤", "fact_key": "commute.preferred_station"}
        _, original = self.write("original", "我从东门站出发。", **fact)
        replaces = {"id": original["id"], "version": original["version"]}
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(self.write, "update-a", "改从南门站出发。", replaces=replaces, **fact)
            second = workers.submit(self.write, "update-b", "改从西门站出发。", replaces=replaces, **fact)
            results = (first.result(), second.result())
        self.assertEqual(sorted(status for status, _ in results), [201, 409])
        winner = next(row for status, row in results if status == 201)
        report = self.check_coverage(fact["topic"], required_facts=[fact["fact_key"]])[1]
        self.assertEqual([row["id"] for row in report["requirements"][0]["evidence"]], [winner["id"]])

    def test_indexed_queries_bypass_full_memory_list_and_follow_edits(self):
        from unittest.mock import patch
        from personal_memory.store import Store

        _, goal = self.write("scope", "要练习离线演示", topic="汇报", kind="goal")
        for i in range(12):
            self.write("noise-" + str(i), "练习汇报，但是另一件事", topic="无关", kind="goal")
        with patch.object(Store, "list", side_effect=AssertionError("full memory listing")):
            self.assertEqual(
                self.check_coverage("汇报", required_kinds=["goal"])[1]["requirements"][0]["matches"], 1)
            status, result = self.request("POST", "/search", {
                "topic": "汇报", "query": "离线演示", "task": "general",
            }, token="reader-token")
            self.assertEqual(status, 200)
            self.assertEqual([row["id"] for row in result["evidence"]], [goal["id"]])
            self.request("PATCH", "/memories/" + goal["id"], {"version": 1, "topic": "内部培训", "readers": []})
            self.assertFalse(self.check_coverage("汇报", required_kinds=["goal"])[1]["complete"])
            self.assertEqual(self.search(query="离线演示", task="general"), [])

    def test_vectors_are_written_once_and_reused_after_restart(self):
        class Embedding:
            database_id = "test-model-v1"

            def __init__(self):
                self.documents = []
                self.queries = []

            def embed_passage(self, text):
                import struct
                self.documents.append(text)
                return struct.pack("<2f", 1, 0) if "预存样例" in text else struct.pack("<2f", 0, 1)

            def embed_query(self, query):
                import struct
                self.queries.append(query)
                return struct.pack("<2f", 1, 0)

        self.stop(self.server, self.thread)
        model = Embedding()
        self.start_with_embedding(model)
        _, relevant = self.write("relevant", "现场没连上网，改用预存样例。", topic="路演")
        self.write("private-vector", "预存样例", topic="路演", readers=[])
        self.assertEqual(len(model.documents), 2)
        query = {"query": "怎样准备离线展示？", "strategy": "semantic"}
        for _ in range(2):
            status, body = self.request("POST", "/search", query, token="reader-token")
            self.assertEqual(status, 200)
            self.assertEqual([row["id"] for row in body["evidence"]], [relevant["id"]])
        self.assertEqual(len(model.documents), 2)
        self.assertEqual(len(model.queries), 2)

        self.stop(self.server, self.thread)
        restarted = Embedding()
        self.start_with_embedding(restarted)
        self.assertFalse(restarted.documents)
        item_path = "/memories/" + relevant["id"]
        self.assertEqual(self.request("PATCH", item_path, {"version": 1, "text": "换成口头讲解。"})[0], 200)
        self.assertEqual(len(restarted.documents), 1)
        self.assertFalse(self.request("POST", "/search", query, token="reader-token")[1]["evidence"])
        self.assertEqual(self.request("PATCH", item_path, {
            "version": 2, "text": "预存样例已经上传。", "readers": [],
        })[0], 200)
        self.assertFalse(self.request("POST", "/search", query, token="reader-token")[1]["evidence"])
        self.assertEqual(self.request("DELETE", item_path, {"version": 3})[0], 200)
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(self.path)) as database:
            self.assertIsNone(database.execute(
                "SELECT 1 FROM memory_vectors WHERE memory_id=?", (relevant["id"],)
            ).fetchone())

    def start_with_embedding(self, model):
        self.server = make_server(self.path, self.clients, port=0, semantic=model)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop, self.server, self.thread)

    def test_topic_alias_and_id_work_across_apps_for_both_search_paths(self):
        status, topic = self.request("POST", "/topics", {"name": "汇报练习"})
        self.assertEqual(status, 201)
        topic_id = topic["id"]
        aliases = "/topics/" + topic_id + "/aliases"
        self.assertEqual(self.request("POST", aliases, {"name": "路演排练"})[0], 201)
        self.assertEqual(self.request("POST", aliases, {"name": "路演排练"})[0], 200)
        self.assertEqual(self.request("POST", aliases, {"name": "另一名称"}, token="reader-token")[0], 403)

        _, saved = self.write("topic-alias", "把内容压到三分钟", topic="路演排练", kind="goal")
        self.assertEqual((saved["topic"], saved["topic_id"]), ("汇报练习", topic_id))
        self.assertEqual(self.write("topic-alias", "把内容压到三分钟", topic="路演排练", kind="goal")[0], 200)
        for scope in ({"topic": "路演排练"}, {"topic_id": topic_id}):
            _, report = self.request("POST", "/coverage", {**scope, "required_kinds": ["goal"]},
                                     token="reader-token")
            self.assertTrue(report["complete"])
            _, result = self.request("POST", "/search", {**scope, "query": "这次练什么？"}, token="reader-token")
            self.assertEqual(result["evidence"][0]["id"], saved["id"])
        self.assertEqual(self.search("路演排练的目标是什么？", "general")[0]["topic_id"], topic_id)
        self.assertEqual(self.request("POST", "/search", {"topic_id": topic_id, "query": "练什么？"},
                                      token="other-token")[0], 404)
        self.assertEqual(self.request("PATCH", "/memories/" + saved["id"],
                                      {"version": 1, "readers": []})[0], 200)
        self.assertEqual(self.search("路演排练的目标是什么？", "general"), [])

    def test_topic_alias_collision_and_topic_id_writes(self):
        _, initial = self.request("POST", "/topics", {"name": "日常安排"})
        _, second = self.request("POST", "/topics", {"name": "汇报"})
        initial_path = "/topics/" + initial["id"] + "/aliases"
        second_path = "/topics/" + second["id"] + "/aliases"
        self.assertEqual(self.request("POST", initial_path, {"name": "汇报"})[0], 409)
        self.assertEqual(self.request("POST", initial_path, {"name": "我的日程"})[0], 201)
        self.assertEqual(self.request("POST", second_path, {"name": "我的日程"})[0], 409)
        self.assertEqual(self.request("DELETE", initial_path, {"name": "日常安排"})[0], 409)
        self.assertEqual(self.request("DELETE", initial_path, {"name": "我的日程"})[0], 200)
        self.assertEqual(self.request("POST", second_path, {"name": "我的日程"})[0], 201)
        payload = {"source_id": "topic-by-id", "topic_id": second["id"], "text": "讲到三分钟",
                   "subject": "self", "occurred_on": "2026-12-08"}
        status, saved = self.request("POST", "/memories", payload, token="writer-token")
        self.assertEqual(status, 201)
        self.assertEqual(saved["topic"], "汇报")
        moved = self.request("PATCH", "/memories/" + saved["id"], {"version": 1, "topic_id": initial["id"]})
        self.assertEqual(moved[1]["topic"], "日常安排")
        self.assertEqual(self.request("POST", "/memories", payload, token="writer-token")[0], 200)
        self.assertEqual(self.request("POST", "/memories", {**payload, "topic": "日常安排", "source_id": "bad-pair"},
                                      token="writer-token")[0], 400)

    def test_topic_deletion_requires_owner_and_no_active_records(self):
        _, saved = self.write("delete-topic", "先练离线演示", topic="试验主题")
        topic = "/topics/" + saved["topic_id"]
        self.assertEqual(self.request("POST", topic + "/aliases", {"name": "试跑用例"})[0], 201)
        self.assertEqual(self.request("DELETE", topic, token="reader-token")[0], 403)
        self.assertEqual(self.request("DELETE", topic)[0], 409)
        self.assertEqual(self.request("DELETE", "/memories/" + saved["id"], {"version": 1})[0], 200)
        self.assertEqual(self.request("DELETE", topic)[0], 200)
        self.assertEqual(self.request("GET", "/topics")[1]["topics"], [])
        self.assertEqual(self.request("POST", "/search", {
            "topic_id": saved["topic_id"], "query": "试跑用例",
        })[0], 404)

    def test_topic_id_does_not_follow_same_name_after_recreation(self):
        resolve = Store.query_topic
        for route, fields in (("/search", {"query": "练什么？"}),
                              ("/coverage", {"required_kinds": ["goal"]})):
            with self.subTest(route=route):
                name = "练习" + route
                _, topic = self.request("POST", "/topics", {"name": name})

                def recreate_after_resolution(store, data, client):
                    scope = resolve(store, data, client)
                    store.drop_topic(client, topic["id"])
                    store.create({"source_id": route, "topic": name, "text": "先练开头",
                                  "subject": "self", "kind": "goal", "occurred_on": "2026-12-08"}, client)
                    return scope

                with patch.object(Store, "query_topic", recreate_after_resolution):
                    status, result = self.request("POST", route, {**fields, "topic_id": topic["id"]})
                self.assertEqual(status, 200)
                if route == "/search":
                    self.assertEqual(result["evidence"], [])
                else:
                    self.assertFalse(result["complete"])

    def test_hybrid_callback_finds_alias_without_lexical_overlap(self):
        self.stop(self.server, self.thread)
        self.start(semantic=lambda query, passages: [0.0] * len(passages))
        _, saved = self.write("pitch", "把内容压到三分钟", topic="汇报练习")
        self.request("POST", "/topics/" + saved["topic_id"] + "/aliases", {"name": "路演排练"})
        status, result = self.request("POST", "/search", {"query": "路演排练", "strategy": "hybrid"},
                                      token="reader-token")
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in result["evidence"]], [saved["id"]])
