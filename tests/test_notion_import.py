import tempfile
import unittest
from pathlib import Path

from personal_memory.workspace import Library, OWNER
from personal_memory.store import Problem

SAMPLE = dict(url="https://app.notion.com/p/" + "a"*32, topic="制陶", text="只在提示下完成。",
              occurred_on="2026-09-22", kind="experience", method="先试烧小块。")


class ImportTests(unittest.TestCase):
    def setUp(self):
        from personal_memory.notion_import import import_rows
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Library(Path(tmp.name) / "workspace.db")
        self.load = lambda *items: import_rows(self.db, list(items))

    def test_import_keeps_source_private_and_never_overwrites_or_restores(self):
        self.assertEqual({"created": 1, "skipped": 1}, self.load(SAMPLE, SAMPLE))
        item, = self.db.list(OWNER)
        self.assertEqual(SAMPLE["url"], item["source_id"])
        self.assertEqual([], item["readers"])
        self.assertEqual(SAMPLE["method"], item["method"])
        self.db.edit(item["id"], {"version": 1, "text": "本机更新。"}, OWNER)
        self.assertEqual(1, self.load(dict(SAMPLE, text="远端更新。"))["skipped"])
        self.assertEqual("本机更新。", self.db.list(OWNER)[0]["text"])
        self.db.edit(item["id"], {"version": 2}, OWNER, delete=True)
        self.assertEqual(1, self.load(SAMPLE)["skipped"])
        self.assertFalse(self.db.list(OWNER))

    def test_invalid_batch_leaves_no_partial_records_or_topics(self):
        for update in (dict(occurred_on="2026-02-31"), dict(url="https://example.org/"),
                       dict(readers=["assistant"]), dict(subject="other")):
            item = dict(SAMPLE, url="https://app.notion.com/p/" + "b"*32)
            item.update(update)
            with self.assertRaises(Problem):
                self.load(SAMPLE, item)
            self.assertEqual([], self.db.list(OWNER))
            self.assertEqual([], self.db.list_topics(OWNER))

    def test_full_access_grant_requires_explicit_import_flag(self):
        self.db.grant(dict(name="书桌", role="reader", scope="all_self"))
        with self.assertRaises(Problem):
            self.load(SAMPLE)
        self.assertFalse(self.db.list(OWNER))
        from personal_memory.notion_import import import_rows
        self.assertEqual(1, import_rows(self.db, [SAMPLE], allow_shared=True)["created"])
