import tempfile
import unittest
from pathlib import Path

from personal_memory.workspace import Library, OWNER
from personal_memory.store import Problem

URL = "https://app.notion.com/p/" + "1"*32


def sample(group="profile", ident=1, **props):
    fields = {"条目": "条件计数", "摘要": "提示后完成", "记录类型": "能力证据",
              "状态": "有效", "date:记录日期:start": "2026-10-08",
              "createdTime": "2026-10-08 16:30:00Z", "url": URL[:-1]+str(ident)}
    return {"group": group, "properties": dict(fields, **props), "body": "测试正文"}


class CatalogTest(unittest.TestCase):
    def setUp(self):
        from personal_memory.catalog import import_catalog
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Library(Path(folder.name)/"test.db")
        self.load = lambda *items: import_catalog(self.db, items)

    def test_source_and_evidence_are_separate(self):
        rows = [sample(), sample("notes", 2), sample("practice", 3, 题目="练习", 作答证据="局部提示后作答"),
                sample("plans", 4, 任务="旅行", 状态="进行中"), sample(ident=5, 状态="待确认"),
                sample(ident=6, 记录类型="背景事实", 条目="填写用学号")]
        self.assertEqual(6, self.load(*rows)["created"])
        self.assertEqual(0, self.load(*rows)["created"])
        state = self.db.dispatch("GET", "/state", {})
        data = {int(r["source_id"][-1]):r for r in state["memories"]}
        self.assertEqual("skill", data[1]["kind"])
        self.assertEqual("knowledge", data[2]["kind"])
        self.assertEqual("exercise", data[3]["kind"])
        self.assertEqual("task", data[4]["kind"])
        self.assertEqual("2026-10-09", data[4]["occurred_on"])
        self.assertIn("局部提示", data[3]["text"])
        self.assertEqual([2,5,6], sorted(n for n,row in data.items() if row["subject"]=="reference"))
        self.assertEqual("测试正文", state["documents"][data[1]["id"]]["body"])
        self.assertNotIn("测试正文", str(self.db.recall(OWNER, {"query":"条件计数"})))
        self.assertFalse(any(row["subject"]!="self" for row in self.db.recall(OWNER, {"query":"条件计数"})["evidence"]))

    def test_partial_failure_is_atomic_and_deleted_source_stays_deleted(self):
        with self.assertRaises(Problem):
            self.load(sample(), sample("unknown", 2))
        self.assertFalse(self.db.list(OWNER))
        self.load(sample())
        item, = self.db.list(OWNER)
        self.db.edit(item["id"], {"text":"本机更正", "version":1}, OWNER)
        self.load(sample(摘要="不覆盖本机更正"))
        self.assertEqual("本机更正", self.db.list(OWNER)[0]["text"])
        self.db.edit(item["id"], {"version":2}, OWNER, delete=True)
        self.load(sample())
        self.assertFalse(self.db.list(OWNER))
        self.assertFalse(self.db.dispatch("GET","/state",{})["documents"])

    def test_unclassified_and_reference_rules(self):
        self.load(sample(记录类型="新类别"))
        self.assertEqual("unclassified", self.db.list(OWNER)[0]["kind"])
        with self.assertRaises(Problem):
            self.db.dispatch("POST","/memories",dict(topic="外语",text="资料",kind="knowledge",
                                                   subject="self",occurred_on="2026-11-01"))
