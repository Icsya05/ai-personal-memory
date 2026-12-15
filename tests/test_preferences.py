import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from personal_memory.workspace import Library, OWNER
from personal_memory.store import Problem

TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()
LATER = (date.today() + timedelta(days=1)).isoformat()


class CurrentPreferences(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Library(Path(tmp.name) / "test.sqlite3")

    def save(self, source, text, client=OWNER, **kw):
        data = dict(topic="饮品", subject="self", kind="preference", text=text,
                    occurred_on=TODAY, source_id=source)
        return self.db.create({**data, **kw}, client)[1]

    def recall(self, client=OWNER):
        return {r["text"] for r in self.db.recall(client, {"query":"饮品"})["evidence"]}

    def test_direct_statements_without_category_and_questions(self):
        row = self.save("a","我喜欢红茶",kind="unclassified")
        self.assertEqual("preference",row["kind"])
        self.save("b","我已经不喜欢红茶了。",kind="unclassified")
        self.assertEqual({"我已经不喜欢红茶了。"},self.recall())
        for i,s in enumerate(["我喜欢红茶吗？","这次我喜欢红茶","她喜欢红茶","我喜欢红茶，但只在夏天"]):
            self.assertEqual("unclassified",self.save("q"+str(i),s,kind="unclassified")["kind"])

    def test_short_statement_alias_retry_deletion(self):
        original = self.save("a", "我喜欢咖啡。")
        self.db.edit_alias(OWNER, original["topic_id"], {"name":"饮料"})
        self.save("tea", "我喜欢茶")
        new = self.save("b", "我现在不喜欢咖啡了", topic="饮料")
        self.assertTrue(self.save("a", "我喜欢咖啡。")["superseded"])
        self.assertEqual({"我喜欢茶","我现在不喜欢咖啡了"}, self.recall())
        self.db.edit(new["id"], {"version":1}, OWNER, delete=True)
        self.assertEqual({"我喜欢茶"}, self.recall())

    def test_late_backfill_and_explicit_replacement_guard(self):
        new = self.save("new", "只喝无糖的", fact_key="coffee.sugar")
        old = self.save("old", "喜欢加糖", fact_key="coffee.sugar", occurred_on=YESTERDAY)
        self.assertTrue(old["superseded"])
        for when in [YESTERDAY, LATER]:
            with self.assertRaises(Problem):
                self.save("bad", "多加糖", fact_key="coffee.sugar", occurred_on=when,
                          replaces=dict(id=new["id"], version=1))
        self.assertEqual({"只喝无糖的"}, self.recall())

    def test_temporary_override_expires_without_destroying_regular_preference(self):
        regular = self.save("a","我喜欢冰的",fact_key="drink.temperature",occurred_on=YESTERDAY)
        self.save("b","今天只喝热的",fact_key="drink.temperature",valid_until=TODAY)
        self.assertEqual({"今天只喝热的"}, self.recall())
        self.assertFalse(self.db.get(regular["id"],OWNER)["superseded"])
        with patch("personal_memory.store.date") as clock:
            clock.today.return_value=date.fromisoformat(LATER)
            self.assertEqual({"我喜欢冰的"}, self.recall())

    def test_subject_context_and_unrelated_kinds(self):
        self.save("a","我喜欢咖啡")
        self.save("b","我不喜欢咖啡",subject="other")
        self.save("c","我不喜欢咖啡",subject="assistant")
        self.save("d","这次给朋友买咖啡",kind="experience")
        self.save("e","我喜欢咖啡色")
        self.save("f","我喜欢咖啡吗？")
        self.assertEqual(4,len(self.recall()))
        self.assertIn("我喜欢咖啡",self.recall())

    def test_independent_grants_resolve_only_visible_versions(self):
        def writer(name,scope):
            grant=self.db.grant(dict(name=name,role="writer",scope=scope))
            return self.db.authorize(grant["config"]["env"]["MEMORY_TOKEN"])
        one, two, both=writer("one","selected"),writer("two","selected"),writer("both","all_self")
        old=self.save("a","我喜欢咖啡",one,occurred_on=YESTERDAY,fact_key="coffee")
        self.save("b","我不喜欢咖啡了",two,fact_key="coffee")
        self.assertEqual({"我喜欢咖啡"},self.recall(one))
        for user in [two,both,OWNER]:
            self.assertEqual({"我不喜欢咖啡了"},self.recall(user))
            self.assertEqual(1,len(self.db.coverage_records(user,"饮品",[],["coffee"])))
            self.assertEqual(1,len(self.db.semantic_records(user,None,"饮品")))
        self.assertFalse(self.db.get(old["id"],one)["superseded"])
        self.assertEqual(1,len(self.db.list(OWNER,active=True)))

    def test_parallel_writers_and_edit_collision(self):
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda n:self.save(str(n),str(n),fact_key="sugar"), range(8)))
        self.assertEqual(1,len(self.recall()))
        other=self.save("other","奶量减半",fact_key="milk")
        with self.assertRaises(Problem):
            self.db.edit(other["id"], {"version":1,"fact_key":"sugar"}, OWNER)
        self.assertEqual(2,len(self.recall()))

    def test_write_failure_cannot_lose_the_previous_preference(self):
        before=self.save("a","我喜欢茶")
        with patch("personal_memory.store.index.update_vector",side_effect=ValueError):
            with self.assertRaises(ValueError):
                self.save("b","我不喜欢茶了")
        self.assertEqual(before,self.db.get(before["id"],OWNER))
