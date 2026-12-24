"""A relation is a search hint. It cannot by itself create a learning record."""
from datetime import date,timedelta
import json
from tempfile import TemporaryDirectory
import unittest

from benchmarks.prerequisites import CASES,PROFILES,fixture,fetch,encode
from personal_memory import projects,prerequisites
from personal_memory.store import Problem


class PrerequisiteTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib,self.client,self.run,self.task,self.add=fixture(temp.name,CASES[0],"unknown")

    def ask(self,query="泰勒公式",**opts):
        return projects.recall(self.lib,self.client,self.run,query,"explain",**opts)

    def ordinary(self,topic,stage,age=1,kind="exercise",visible=True,**opts):
        return self.lib.dispatch("POST","/memories",dict(topic=topic,kind=kind,subject="self",
              text="【"+stage+"】不应带出完整解法",occurred_on=str(date.today()-timedelta(days=age)),
              readers=[self.client["app"]] if visible else [],**opts))["id"]

    def test_subject_matrix(self):
        for case in CASES:
            for p,profile in enumerate(PROFILES):
                with self.subTest(target=case[1],profile=profile),TemporaryDirectory() as tmp:
                    lib,client,run,_,_=fixture(tmp,case,profile)
                    result=fetch(lib,client,run,case,True)
                    refs=result.get("prerequisites",[])
                    self.assertLessEqual(len(encode(result)),1200)
                    self.assertNotIn("已经归档",encode(result))
                    self.assertNotIn("和本题无关",encode(result))
                    if p<2:
                        self.assertEqual(refs[0]["knowledge"],case[3+p][0])
                        self.assertIn(case[3+p][1],refs[0]["observation"])
                        self.assertFalse(result["attempts"])
                    elif p==2:
                        self.assertEqual(result["attempts"][0]["gap"],case[5])
                        self.assertTrue(all("独立完成" in r["observation"] for r in refs))
                    else:
                        self.assertFalse(refs or result["attempts"])
                    self.assertNotIn("prerequisites",fetch(lib,client,run,case,False))

    def test_recheck_dates_and_corrections(self):
        original=self.add("阶乘",9,"仍有疑问","漏掉因子")
        self.add("阶乘",9,"独立完成")
        self.add("阶乘",8,"看过答案")
        self.assertIn("未见跨日",self.ask()["prerequisites"][0]["observation"])
        self.add("阶乘",5,"独立完成")
        self.add("阶乘",5,"独立完成")
        first=self.ask()["prerequisites"][0]
        self.assertEqual(first["id"],original)
        self.assertIn("1 天",first["observation"])
        last=self.add("阶乘",2,"独立完成")
        second=self.ask()["prerequisites"][0]
        self.assertEqual(second["id"],last)
        self.assertNotIn("漏掉因子",encode(second))
        again=self.add("阶乘",1,"提示后完成","又漏掉了")
        self.assertEqual(self.ask()["prerequisites"][0]["id"],again)
        self.lib.dispatch("DELETE","/projects/entry",dict(task_id=self.task,id=again,version=1))
        self.assertEqual(self.ask()["prerequisites"][0]["id"],last)

    def test_missing_and_ineligible_evidence_does_not_become_a_weakness(self):
        for age,stage,review in ((91,"仍有疑问","keep"),(4,"提示后完成","resolved"),
                                 (1,"看过答案","normal"),(-1,"仍有疑问","normal")):
            self.add("高阶导数",age,stage,review=review)
        self.add("阶乘",0,"过程记录")
        self.ordinary("阶乘","仍有疑问",visible=False)
        self.ordinary("高阶导数","仍有疑问",age=20,valid_until=str(date.today()-timedelta(days=1)))
        other=self.lib.dispatch("POST","/projects",dict(title="其他",goal="其他",readers=[self.client["app"]]))
        self.lib.dispatch("POST","/projects/entry",dict(task_id=other["id"],title="私人练习",body="没做出来",
            stage="仍有疑问",knowledge="阶乘",kind="attempt",occurred_on=str(date.today())))
        self.assertNotIn("prerequisites",self.ask())
        self.assertNotIn("prerequisites",projects.recall(self.lib,self.client,self.run,"泰勒公式"))

    def test_ordinary_and_task_are_combined_without_disclosing_other_records(self):
        key=self.ordinary("高阶导数","提示后完成",age=9)
        self.add("高阶导数",6,"独立完成")
        self.ordinary("高阶导数","独立完成",age=4,visible=False)
        r=self.ask()["prerequisites"][0]
        self.assertEqual(r["source"],"ordinary")
        self.assertEqual(r["id"],key)
        self.assertIn("1 天",r["observation"])
        self.assertNotIn("完整解法",encode(r))
        self.ordinary("高阶导数","独立完成",age=2)
        self.assertIn("2 天",self.ask()["prerequisites"][0]["observation"])
        self.lib.dispatch("DELETE","/connections/"+self.client["app"],{})
        with self.assertRaises(Problem):
            self.ask()

    def test_custom_cues_are_ephemeral_and_alias_aware(self):
        header=projects.inspect_task(self.lib,self.task,"")["task"]
        self.lib.dispatch("PATCH","/projects",dict(header,label_rules="知识点：明暗层次、明度分组"))
        key=self.add("明暗层次",0,"仍有疑问","灰部和暗部混了")
        cues=["明度分组","明暗层次","静物素描"]
        r=self.ask("静物素描",prerequisites=cues)
        self.assertEqual([a["id"] for a in r["prerequisites"]],[key])
        self.assertNotIn("prerequisites",self.ask("静物素描"))
        for bad in ("明暗层次",[""],[True],["大"*121],["一","二","三","四"]):
            with self.assertRaises(Problem):
                self.ask("静物素描",prerequisites=bad)

    def test_alias_no_fuzzy_symbol_or_recursive_expansion(self):
        self.add("循环条件",3,"仍有疑问","闭区间边界")
        self.assertIn("闭区间边界",encode(self.ask("折半查找")))
        self.assertNotIn("prerequisites",self.ask("二分查找树"))
        self.assertNotIn("prerequisites",self.ask("二分查找",prerequisites=[]))
        self.add("交集",0,"提示后完成")
        self.assertNotIn("prerequisites",self.ask("贝叶斯公式"))
        self.add("C++",0,"仍有疑问")
        self.ordinary("MB","提示后完成")
        self.assertNotIn("prerequisites",self.ask("性能分析",prerequisites=["C#","Mb"]))

    def test_direction_and_frequency(self):
        self.add("泰勒公式",2,"仍有疑问")
        self.assertNotIn("prerequisites",self.ask("阶乘"))
        self.add("高阶导数",2,"提示后完成","忘了继续求导")
        item=self.ask("三阶近似",facets={"knowledge":"泰勒公式"})
        self.assertEqual(item["prerequisites"][0]["knowledge"],"高阶导数")
        self.assertNotIn("prerequisites",self.ask("泰勒公式",prerequisites=["阶乘"]))
        before=self.lib.dispatch("POST","/projects/view",dict(task_id=self.task))["entries"]
        for _ in range(3):
            self.ask()
        self.assertEqual(before,self.lib.dispatch("POST","/projects/view",dict(task_id=self.task))["entries"])

    def test_size_preserves_current_attempt(self):
        self.add("阶乘",2,"提示后完成","错"*300)
        self.add("高阶导数",5,"仍有疑问","旧"*400)
        self.add("泰勒公式",1,"仍有疑问","当前卡点"*145,ability="识别条件"*26,approach="做法"*310)
        self.lib.dispatch("POST","/projects/entry",dict(task_id=self.task,title="课程讲义",kind="material",
            source="第七章",body="泰勒公式见教材。"*90,occurred_on=str(date.today())))
        r=self.ask(stuck=True)
        self.assertLessEqual(len(encode(r)),1200)
        self.assertEqual(len(r["attempts"]),1)
        self.assertIn("当前卡点",r["attempts"][0]["gap"])
        self.assertIn("prerequisites",r)
        self.assertLessEqual(len(r["prerequisites"]),2)
        self.assertNotIn("旧"*100,encode(r))

    def test_unrelated_ability_and_answer_views_do_not_erase_or_invent_gaps(self):
        key=self.add("高阶导数",8,"提示后完成","漏掉内层求导",ability="复合函数求导")
        for age in (6,4):
            self.add("高阶导数",age,"独立完成",ability="幂函数求导")
        self.add("高阶导数",1,"看过答案","解答里说要检查端点",ability="识别条件")
        refs=self.ask()["prerequisites"]
        self.assertEqual([r["id"] for r in refs],[key])
        self.assertEqual(refs[0]["ability"],"复合函数求导")
        self.assertNotIn("端点",encode(refs))

    def test_out_of_vocabulary_are_supplied_by_the_caller(self):
        for target,topic,actual in [
                ("色彩透视","冷暖对比","把暖光下的投影画成了同一暖色"),
                ("财务报表分析","流动比率","错把全部资产算成流动资产"),
                ("文言文翻译","宾语前置","没有把代词宾语还原"),
                ("咖啡萃取","粉水比","把出液量当成注水量")]:
            key=self.add(topic,1,"仍有疑问",actual)
            self.assertNotIn("prerequisites",self.ask(target))
            out=self.ask(target,prerequisites=[topic])
            self.assertEqual(out["prerequisites"][0]["id"],key)
            self.assertIn(actual,encode(out))

    def test_three_simultaneous_gaps_bounded_and_current_answer_has_priority(self):
        for i,name in enumerate(("高阶导数","阶乘","函数极限")):
            self.add(name,i+1,"仍有疑问","前提"+str(i))
        current=self.add("泰勒公式",0,"仍有疑问","展开中心写错")
        result=self.ask()
        self.assertEqual(result["attempts"][0]["id"],current)
        self.assertEqual([r["knowledge"] for r in result["prerequisites"]],["高阶导数","阶乘"])
        self.assertLessEqual(len(encode(result)),1200)

    def test_only_direct_named_labels_even_if_term_is_somewhere_in_a_text(self):
        self.ordinary("实习","仍有疑问",kind="experience")
        self.add("无关",1,"仍有疑问","我在这里提到高阶导数")
        self.ordinary("阶乘","独立完成",kind="skill")
        self.assertNotIn("prerequisites",self.ask())
        r=self.ask("内容",prerequisites=["实习"])
        self.assertNotIn("prerequisites",r)

    def test_large_task_uses_the_same_evidence_after_label_lookup(self):
        from personal_memory import practice
        ref=self.add("幂函数求导",3,"仍有疑问","负号",ability="检查符号")
        with self.lib.connection(write=True) as db:
            db.executemany("INSERT INTO project_label_keys VALUES (?,?,?,?,?,?)",
                [(str(i),self.task,"无关"+str(i),"无关能力"+str(i),"","") for i in range(2000)])
            direct=practice.changes(db,self.task,date.today(),"幂函数求导")
            by_skill=practice.changes(db,self.task,date.today(),"检查符号")
            by_attempt=practice.changes(db,self.task,date.today(),"负号",[dict(knowledge="幂函数求导",ability="检查符号")])
            self.assertEqual(direct[0]["evidence_id"],ref)
            self.assertEqual(direct,by_skill)
            self.assertEqual(direct,by_attempt)
            self.assertFalse(practice.changes(db,self.task,date.today(),"无关课程"))

    def test_serialized_limit_even_with_escaped_and_multilingual_labels(self):
        from personal_memory import teaching
        from random import Random
        rand=Random(42)
        base=self.ask()
        for number in range(300):
            def text(size):
                return "".join(rand.choices('长λ\\🌱\n\t"',k=rand.randrange(1,size+1)))
            base["prerequisites"]=[dict(knowledge=text(120),ability=text(120),source="task",id=str(n)*32,
                occurred_on=str(date.today()),stage="仍有疑问",gap=text(64),independent_days=0) for n in (1,2)]
            base["task"].update(title=text(98),goal=text(1500))
            base["attempts"]=[dict(stage="独立完成",occurred_on=str(date.today()),id="c"*32,gap=text(180),approach=text(120))]
            r=teaching.packet(base,"例子",stuck=bool(number%2))
            self.assertLessEqual(len(encode(r)),1200)
            self.assertEqual(r["attempts"][0]["stage"],"独立完成")
            for row in r.get("prerequisites",[]):
                self.assertEqual(len(row["id"]),32)
