from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from personal_memory.workspace import Library, OWNER


class Evidence(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Library(Path(tmp.name)/"db.sqlite")
        self.day = date.today()

    def save(self, text, kind="exercise", days=1, **more):
        return self.lib.dispatch("POST", "/memories", dict(
            topic="算法", subject="self", kind=kind, text=text,
            occurred_on=(self.day-timedelta(days=days)).isoformat(), **more))

    def find(self, query, **kw):
        return self.lib.recall(OWNER, dict(query=query, **kw))["evidence"]

    def test_short_terms_time_and_recall_rank(self):
        self.save("【独立完成】计数排序", days=3700)
        self.save("【看过答案】计数排序", days=0)
        self.save("【独立完成】计数排序", days=7)
        self.save("计数排序 未来练习", days=-1)
        hits = self.find("排序")
        self.assertEqual([7,0,3700],[r["days_ago"] for r in hits])
        self.assertEqual(["独立完成","看过答案","独立完成"],[r["stage"] for r in hits])
        self.assertEqual([], self.find("统计"))
        self.assertEqual(hits[0]["id"], self.find("排序",limit=1)[0]["id"])

    def test_profiles_survive_many_distractors(self):
        for i in range(8):
            self.save("动态规划 练习"+str(i))
        for kind,text in [("background","高三"),("skill","只会递推"),("goal","想进省队"),
                          ("time","仅周末有空"),("constraint","只用手机")]:
            self.save(text,kind)
        self.assertEqual(["goal","skill","time","constraint"],
            [r["kind"] for r in self.find("算法 动态规划", task="plan", limit=4)])
        self.assertEqual(["skill","goal","background","exercise"],
            [r["kind"] for r in self.find("算法 动态规划", task="explain", limit=4)])

    def test_other_to_self_recovery_intent_is_cleared_on_delete(self):
        row=self.save("原先记错了对象","experience")
        for subject in ["other","self"]:
            row=self.lib.edit(row["id"],dict(version=row["version"],subject=subject),OWNER)
        read=lambda: self.lib.dispatch("GET","/cloud/read",{})["records"][0]
        self.assertTrue(read()["restoring"])
        self.lib.edit(row["id"],dict(version=row["version"]),OWNER,delete=True)
        self.assertEqual({"id":row["id"],"deleted":True},read())
