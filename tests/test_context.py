from datetime import date, timedelta
from tempfile import TemporaryDirectory
from unittest import TestCase
from pathlib import Path

from personal_memory.workspace import Library, OWNER
from personal_memory.store import Problem
from benchmarks.transfer import EXAMPLES, NEGATIVES, samples


class ContextTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib=Library(Path(tmp.name)/"test.db")
        self.n=0
        grant=self.lib.grant(dict(name="只读",role="reader",scope="selected"))
        self.reader=self.lib.authorize(grant["config"]["env"]["MEMORY_TOKEN"])

    def day(self, days):
        return (date.today()-timedelta(days=days)).isoformat()

    def save(self,text,kind="experience",topic="算法",days=0,**extra):
        self.n+=1
        data=dict(text=text,kind=kind,topic=topic,source_id=str(self.n),subject="self",
                  readers=[self.reader["app"]],occurred_on=self.day(days))
        return self.lib.create({**data,**extra},OWNER)[1]

    def find(self,query,client=None,**opts):
        return self.lib.recall(client or self.reader,dict(query=query,**opts))["evidence"]

    def test_different_surface_and_no_evidence(self):
        for _,topic,text,method in samples():
            self.save(text,topic=topic,method=method)
        for topic,_,query,cue in EXAMPLES:
            with self.subTest(query=query):
                hits=self.find(query,task="analogy",method=cue)
                self.assertEqual(topic,hits[0]["topic"])
                self.assertIn("做法",hits[0]["reason"])
        for q in NEGATIVES:
            self.assertEqual([],self.find(q,task="analogy"))
        self.assertFalse(self.find("分段过渡",task="analogy",topic="借阅室"))
        self.assertEqual("山路标记",self.find("统计各字母出现的次数")[0]["topic"])

    def test_named_method_is_exact_in_both_directions(self):
        from personal_memory.transfer import GUIDE
        from personal_memory.context import patterns, RULES
        self.assertEqual(set(GUIDE), {label for label,_,_ in RULES})
        for label in GUIDE:
            self.assertEqual({label}, patterns(label))
        good=self.save("换机之前留了通讯录副本",method="先备份，出错可恢复")
        self.save("只有版本号相近",method="保护网络，记录版本")
        self.save("私有",method="保护可回退版本",readers=[])
        hits=self.find("改配置",task="analogy",method="保护可回退版本")
        self.assertEqual([good["id"]],[r["id"] for r in hits])
        self.assertEqual(["保护可回退版本"],hits[0]["patterns"])
        old=self.save("对账",method="对照核验")
        with self.lib.connection(write=True) as db:
            db.execute("DELETE FROM method_patterns_v1")
            db.execute("DELETE FROM memory_terms WHERE term LIKE 'pattern:%'")
        self.lib=Library(self.lib.path)
        self.assertEqual(old["id"],self.find("两份清单交叉核对",task="analogy")[0]["id"])

    def test_conflicting_hint_abstains_and_question_is_not_proof(self):
        self.save("以前用过小样",method="先试后推广")
        q="合同周二到期，怎么倒排每天的任务？"
        self.save("当时只问了问题",method=q)
        self.assertFalse(self.find(q,task="analogy",method="先试后推广"))
        self.assertFalse(self.find(q,task="analogy"))
        good=self.save("组织活动按结束时间倒排",method="逆向推导")
        self.assertEqual([good["id"]],[r["id"] for r in self.find(q,task="analogy")])

    def test_duplicate_channels_keep_method_reason(self):
        self.save("我整理过库存和编号",topic="仓库",method="小范围试点，再推广")
        self.save("采购也谈过试点和推广",topic="采购")
        rows=self.find("采购如何试点后再推广")
        self.assertEqual("仓库",rows[0]["topic"])
        self.assertTrue(rows[0]["patterns"])
        self.assertEqual(len(rows),len({r["id"] for r in rows}))

    def test_no_backdoor_through_concepts_or_history(self):
        a=self.save("单独记录",method="小批试行再扩大范围")
        for extra in [dict(subject="other"),dict(readers=[]),dict(days=4,valid_until=self.day(1))]:
            self.save("无权查看",method="小批试行再扩大范围",**extra)
        args=dict(query="先试点再推广",task="analogy")
        self.assertEqual([a["id"]],[r["id"] for r in self.find(**args)])
        self.lib.edit(a["id"],dict(version=1,method="其他做法"),OWNER)
        self.assertFalse(self.find(**args))
        with self.assertRaises(Problem):
            self.find("越权",method=42)

    def test_profile_view_is_scoped_before_matching(self):
        key="profile.target"
        old=self.save("报考甲校","goal",days=100,fact_key=key)
        now=self.save("准备乙校","goal",days=4,fact_key=key)
        self.save("过期临时目标","goal",days=2,valid_until=self.day(1),fact_key=key)
        secret=self.save("准备丙校","goal",fact_key=key,readers=[])
        self.assertFalse(self.find("报考甲校"))
        self.assertEqual([now["id"]],[x["id"] for x in self.find("算法",task="plan")])
        self.assertEqual([secret["id"]],[x["id"] for x in self.find("算法",OWNER,task="plan")])
        self.assertTrue(self.lib.get(old["id"],OWNER))
        self.save("同时准备英语","goal",fact_key="profile.english")
        self.assertEqual(2,len(self.find("算法")))

    def test_profile_and_practice_require_a_visible_anchor(self):
        self.save("高三","background",topic="本人",fact_key="profile.global.stage")
        self.save("周日有空","time",fact_key="profile.free")
        self.save("准备面试","goal",topic="职场",fact_key="profile.job")
        self.save("会写递推","skill",fact_key="skill.dp")
        for days,stage in [(190,"独立完成"),(7,"独立完成"),(7,"独立完成"),(1,"提示后完成"),(0,"看过答案")]:
            self.save(f"【{stage}】背包状态","exercise",days=days,fact_key="skill.dp")
        self.save("【独立完成】背包状态","exercise",fact_key="skill.dp",readers=[])
        self.save("【独立完成】背包状态","exercise",fact_key="skill.other")
        hits=self.find("背包状态",task="explain")
        self.assertIn("高三",[r["text"] for r in hits])
        self.assertNotIn("准备面试",[r["text"] for r in hits])
        skill=next(r for r in hits if r["kind"]=="skill")
        stats=skill["practice"]
        self.assertEqual((2,5,7),(stats["independent_days"],stats["attempts"],stats["days_since_independent"]))
        self.assertTrue(stats["needs_review"])
        self.assertEqual(["看过答案"],stats["latest_stages"])
        self.assertIn("周日有空",[r["text"] for r in self.find("背包状态",task="plan")])
        self.assertFalse(self.find("天文观测",task="plan"))
        self.assertNotIn("高三",[r["text"] for r in self.find("背包状态",task="explain",topic="算法")])
