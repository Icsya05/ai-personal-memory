"""Evidence selection through the actual task and ordinary-memory permission boundary."""
from datetime import date,timedelta
from tempfile import TemporaryDirectory
import unittest
from benchmarks.teaching import setup,CASES,encode
from personal_memory import projects
from personal_memory.store import Problem


class Teaching(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib,self.client,self.open=setup(tmp.name,CASES[1])
        self.task=self.open["task"]["id"]
        self.run=self.open["run_id"]
        self.today=str(date.today())

    def get(self,q="函数单调性",**kwargs):
        return projects.recall(self.lib,self.client,self.run,q,"explain",**kwargs)

    def add(self,kind,title,body,**kw):
        return self.lib.dispatch("POST","/projects/entry",dict(task_id=self.task,kind=kind,
            title=title,body=body,occurred_on=self.today,**kw))["id"]

    def ordinary(self,kind,topic,text,visible=True,**kw):
        return self.lib.dispatch("POST","/memories",dict(kind=kind,topic=topic,text=text,
            subject="self",readers=[self.client["app"]] if visible else [],occurred_on=self.today,**kw))["id"]

    def test_distinct_signals_with_no_duplicate_gap(self):
        r=self.get()
        self.assertLessEqual(len(encode(r)),1200)
        self.assertEqual(len(r["attempts"]),1)
        self.assertEqual(encode(r).count(CASES[1][5]),1)
        for signal in ("竞赛","提示后完成","任取两个自变量","因式分解","一次只问"):
            self.assertIn(signal,encode(r))
        for noise in ("报名地点","法语","印务","索引","章节排版"):
            self.assertNotIn(noise,encode(r))

    def test_earlier_example_waits_until_stuck(self):
        key=self.add("attempt","同构的旧题","题干和最终答案",knowledge="计数",ability="逐次处理",
                     approach="每扫描一个字符就累加一次",stage="独立完成")
        self.assertNotIn("累加",encode(self.get("计数")))
        self.assertNotIn("题干和最终答案",encode(self.get("计数")))
        hint=self.get("计数",stuck=True)
        self.assertEqual(hint["attempts"][0]["id"],key)
        self.assertIn("累加",encode(hint))
        self.assertNotIn("题干和最终答案",encode(hint))
        with self.assertRaises(Problem):
            self.get("计数",stuck="false")

    def test_only_linked_or_visible_basics(self):
        hidden=self.ordinary("skill","函数单调性","跨权限机密",False)
        known=self.ordinary("background","当前基础","之前只接触过有理数")
        self.lib.dispatch("POST","/projects/entry",dict(kind="link",task_id=self.task,occurred_on=self.today,ref_id=known))
        self.ordinary("preference","写作教学","只使用诗歌讲解")
        self.ordinary("background","英语课程","英语语法零基础")
        r=encode(self.get("差商"))
        self.assertIn("有理数",r)
        for s in (hidden,"跨权限机密","英语","诗歌","任取两个"):
            self.assertNotIn(s,r)

    def test_long_text_keeps_citation_and_hard_cap(self):
        phrase="螺距校准"
        key=self.add("material","校准手册","封面\f"+"甲"*420+phrase+"必须使用 B7 量规。"+"乙"*1400,
                     source="操作手册",edition="第三版")
        self.add("progress","很长的进度","内容"*3400,next_step="继续"*150)
        self.add("attempt","校准","重复"*3000,ability="测量"*60,gap="误差"*900,
                 stage="仍有疑问",knowledge=phrase)
        r=self.get(phrase)
        self.assertLessEqual(len(encode(r)),1200)
        self.assertEqual(r["materials"][0]["part"],"2.1")
        self.assertEqual(r["materials"][0]["id"],key)
        self.assertIn("B7",r["materials"][0]["excerpt"])
        self.assertEqual(r["materials"][0]["edition"],"第三版")
        self.assertLessEqual(len(encode(projects.open_task(self.lib,self.client,self.task))),1500)

    def test_no_guess_about_ability_and_no_automatic_new_writes(self):
        r=self.get("遥感波段")
        self.assertFalse(r["ability_changes"] or r["attempts"] or r["materials"])
        self.assertFalse(any(x["kind"]=="skill" for x in r["supplement"]))
        self.assertEqual(self.lib.dispatch("POST","/projects/view",dict(task_id=self.task))["task"]["version"],1)

    def test_paged_discovery_no_omissions_or_cross_grant(self):
        ids={self.task}
        for n in range(14):
            r=self.lib.dispatch("POST","/projects",dict(title="项目"+str(n),goal="详细目标"*360,
                readers=[self.client["app"]] if n!=9 else []))
            if n!=9:
                ids.add(r["id"])
        offset=0
        seen=[]
        while True:
            page=projects.open_task(self.lib,self.client,None,offset=offset)
            self.assertLessEqual(len(encode(page)),1500)
            seen.extend(r["id"] for r in page["tasks"])
            if "next_offset" not in page:
                break
            self.assertGreater(page["next_offset"],offset)
            offset=page["next_offset"]
        self.assertEqual(len(seen),len(ids))
        self.assertEqual(set(seen),ids)
        with self.assertRaises(Problem):
            projects.open_task(self.lib,self.client,None,offset=-1)

    def test_visible_current_global_stage_when_no_topic_anchor(self):
        for label,visible in [("高三",True),("大学一年级",True),("私人状态",False)]:
            self.ordinary("background","本人",label,visible,fact_key="profile.global.stage")
        evidence=encode(self.get("天文摄影"))
        self.assertIn("大学一年级",evidence)
        self.assertNotIn("高三",evidence)
        self.assertNotIn("私人状态",evidence)

    def test_priority_before_truncation_and_real_admin_queries(self):
        self.add("material","实验评分表","实验报告引用 R17 数据",source="导师")
        for n in range(5):
            self.add("material","征订"+str(n),"实验报告的打印报价。",source="印务")
        self.assertIn("R17",encode(self.get("实验报告")))
        self.assertIn("打印报价",encode(self.get("打印")))
        self.assertIn("打印报价",encode(projects.recall(self.lib,self.client,self.run,"实验报告")))

    def test_stuck_method_analogy_and_stage_controls(self):
        self.ordinary("exercise","计数练习","【独立完成】扫描字符并累加，结尾没有再遍历",method="扫描一次，每遇到字母就给对应的次数桶加一")
        result=self.get("统计客流",method="扫描一次，每遇到字母就给对应的次数桶加一",stuck=True)
        self.assertIn("次数桶",encode(result))
        self.assertNotIn("次数桶",encode(self.get("统计客流",method="扫描一次，每遇到字母就给对应的次数桶加一")))
        self.add("attempt","示范","看完完整答案",knowledge="除法",stage="看过答案",approach="老师替我做了")
        self.assertNotIn("老师替我",encode(self.get("除法",stuck=True)))

    def test_stress_budget_and_recoverable_source(self):
        from personal_memory import teaching
        from copy import deepcopy
        import random
        randomizer=random.Random(17)
        original=self.get()
        original["materials"]=[dict(id="f"*32,title="讲义",source="课程",part="1.1",excerpt="正文")]
        for i in range(250):
            item=deepcopy(original)
            def noise(n):
                return "".join(randomizer.choices('a汉🌱\\\n"\t',k=randomizer.randrange(1,n+1)))
            item["task"].update(title=noise(95),goal=noise(1900))
            item["attempts"][0].update(gap=noise(900),knowledge=noise(100),ability=noise(120),approach=noise(130))
            item["materials"][0].update(excerpt=noise(780),source=noise(600),title=noise(150))
            result=teaching.packet(item,"条件",stuck=bool(i%2))
            self.assertLessEqual(len(encode(result)),1200)
            self.assertEqual(result["run_id"],self.run)
            self.assertEqual(result["task"]["id"],self.task)
            self.assertEqual(result["attempts"][0]["stage"],"提示后完成")
            for row in result["materials"]:
                self.assertEqual(row["part"],"1.1")
                self.assertEqual(row["id"],"f"*32)

    def test_examples_kept_for_learning_not_for_print_logistics(self):
        with TemporaryDirectory() as folder:
            lib,client,opened=setup(folder,CASES[0])
            response=projects.recall(lib,client,opened["run_id"],"函数单调性","explain")
            self.assertFalse(response["attempts"])
            self.assertIn("还没学导数",encode(response))
        self.add("material","代码示例","输出一行时可以用打印函数。",source="讲义")
        self.assertIn("打印函数",encode(self.get("输出一行")))
