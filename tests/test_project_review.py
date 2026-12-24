"""Regression cases for compact, evidence-based practice recall."""
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from personal_memory import projects
from personal_memory.workspace import Library


class ReviewTest(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.lib=Library(Path(folder.name)/"tasks.db")
        grant=self.lib.grant(dict(name="teacher",role="writer",scope="selected"))
        self.client=self.lib.authorize(grant["config"]["env"]["MEMORY_TOKEN"])
        self.task=self.new_task()
        self.run=projects.open_task(self.lib,self.client,self.task)["run_id"]

    def new_task(self):
        return self.lib.dispatch("POST","/projects",dict(
            title="数学练习",goal="检验迁移",readers=[self.client["app"]]))["id"]

    def add(self,age,stage="独立完成",**changes):
        data=dict(kind="attempt",occurred_on=(date.today()-timedelta(days=age)).isoformat(),
                  title="练习 "+str(age),body="从两边逼近",knowledge="数列极限",ability="估计误差",
                  method="夹逼",family="有界因子与无穷小",stage=stage,task_id=self.task)
        return self.lib.dispatch("POST","/projects/entry",dict(data,**changes))["id"]

    def find(self,q="数列极限",**opts):
        return projects.recall(self.lib,self.client,self.run,q,**opts)["attempts"]

    def rules(self,rules,task=None):
        t=projects.inspect_task(self.lib,task or self.task,"")["task"]
        return self.lib.dispatch("PATCH","/projects",dict(t,label_rules=rules))

    def test_known_aliases_keep_raw_evidence_and_recall_both_directions(self):
        gap=self.add(10,"提示后完成",method="夹挤定理",gap="漏掉绝对值")
        head=self.add(2,method="夹逼法")
        self.add(1,method="放缩法",body="不适合直接套夹逼法")
        for name in ("夹挤定理","夹逼法","夹逼","迫敛定理"):
            with self.subTest(name=name):
                row,=self.find(name,facets={"method":name,"ability":"估计误差"})
                self.assertEqual(row["id"],head)
                self.assertEqual(row["method"],"夹逼法")
                self.assertEqual(row["practice"]["evidence_id"],gap)
                self.assertEqual(row["practice"]["independent_days"],1)
                self.assertEqual(self.find(name)[0]["id"],head)
        original=self.lib.dispatch("POST","/projects/read",dict(id=gap,task_id=self.task))
        self.assertEqual(original["method"],"夹挤定理")
        self.assertEqual(len(self.find()),2)
        self.assertFalse(self.find("夹挤定理",facets={"knowledge":"夹逼法"}))

    def test_custom_rules_are_local_reversible_and_apply_to_old_entries(self):
        self.add(5,"仍有疑问",method="回放核查",gap="缺时间戳")
        head=self.add(2,method="重看录像")
        other=self.new_task()
        self.add(1,task_id=other,method="重看录像")
        self.assertEqual(len(self.find()),2)
        rules="方法：回放核查、重看录像、逐帧复盘"
        self.rules(rules)
        hit,=self.find("逐帧复盘")
        self.assertEqual(hit["id"],head)
        self.assertEqual(hit["practice"]["prior_gap"],"缺时间戳")
        self.assertNotIn("label_rules",projects.recall(self.lib,self.client,self.run,"逐帧复盘")["task"])
        self.assertFalse(projects.inspect_task(self.lib,other,"逐帧复盘")["attempts"])
        self.assertFalse(self.find("数列极限",facets={"ability":"逐帧复盘"}))
        self.rules("")
        self.assertFalse(self.find("逐帧复盘"))
        self.assertEqual(len(self.find()),2)
        self.assertFalse(any("archive_reason" in r and r["archive_reason"]
                             for r in projects.inspect_task(self.lib,self.task,"")["entries"]))

    def test_no_fuzzy_merge_of_formula_names_families_or_methods(self):
        for a,b in (("C++","C#"),("x²","x2"),("夹逼法","夹逼法的反例"),
                    ("二分查找","二叉搜索树"),("前缀和","差分"),("MB","Mb")):
            with self.subTest(a=a):
                ident=self.add(2,method=a,family=a+"练习")
                self.add(1,method=b,family=a+"练习")
                self.assertEqual([r["id"] for r in self.find(facets={"method":a})],[ident])
        self.add(1,family="夹逼法")
        self.add(3,family="夹挤定理")
        self.assertEqual(len(self.find("夹逼",facets={"method":"夹逼"})),2)

    def test_symbol_only_distinctions_do_not_leak_via_keyword_fallback(self):
        self.add(1,method="C#")
        self.assertFalse(self.find("C++"))
        self.add(2,method="x2")
        self.assertFalse(self.find("x²"))
        self.add(3,method="C++")
        self.assertEqual([r["method"] for r in self.find("C++")],["C++"])

    def test_conflicting_or_invalid_rules_do_not_change_task(self):
        from personal_memory.store import Problem
        for value in ("方法：左、右\n方法：右、中","方法：夹逼法、二分查找",
                      "知识点：", "方法：甲、", "字段：甲、乙", "方法：甲、甲", ["abc"]):
            with self.subTest(value=value),self.assertRaises(Problem):
                self.rules(value)
        self.assertEqual(projects.inspect_task(self.lib,self.task,"")["task"]["version"],1)

    def test_previous_index_can_be_repaired_without_changing_original_records(self):
        first=self.add(5,"提示后完成",method="折半查找",gap="区间没有缩小")
        self.add(2,method="二分查找")
        with self.lib.connection(write=True) as db:
            # Simulate the previous preview's three-column group projection.
            db.execute("DELETE FROM project_groups WHERE id=?",(first,))
            db.execute("INSERT INTO project_groups VALUES (?,?,?)",(first,self.task,"old"))
            db.execute("DELETE FROM project_label_keys WHERE id=?",(first,))
        self.lib=Library(self.lib.path)
        row,=self.find("二分搜索")
        self.assertEqual(row["practice"]["evidence_id"],first)
        self.assertEqual(row["practice"]["attempts"],2)

    def test_scoped_label_suggestions_only_return_active_names(self):
        self.add(2,method="夹挤定理")
        self.add(3,method="夹逼法")
        self.add(2,method="过期",review="resolved")
        self.add(2,method="其他任务",task_id=self.new_task())
        self.add(-1,method="将来")
        self.add(1200,method="久远")
        self.add(1,method="不再使用",review="archive")
        self.add(2,method="重复使用",knowledge="几何")
        def names(**opts):
            return projects.suggestions(self.lib,self.client,self.run,"method",**opts)["labels"]
        self.assertEqual(set(names()),{"夹逼定理","重复使用"})
        self.assertEqual(names(hint="夹挤"),["夹逼定理"])
        self.assertEqual(names(hint="迫敛定理"),["夹逼定理"])
        self.assertEqual(names(knowledge="几何"),["重复使用"])
        for i in range(8):
            self.add(1,method=f"独立方法{i}")
        self.assertLessEqual(len(names()),6)
        from personal_memory.store import Problem
        with self.assertRaises(Problem):
            projects.suggestions(self.lib,self.client,self.run,"title")

    def test_method_examples_are_short_scoped_and_not_question_bodies(self):
        self.add(4,approach="分别求上下界",body="私有正文",gap="卡点文字")
        self.add(2,task_id=self.new_task(),approach="别的任务")
        self.add(1,review="archive",approach="已归档")
        self.add(1,review="resolved",approach="已解决")
        self.add(1,stage="看过答案",approach="教材做法")
        self.add(1,approach="长"*90)
        self.add(1,knowledge="函数极限",approach="别的知识点")
        self.add(-1,approach="未来记录")
        self.add(1200,approach="过期记录")
        data=projects.suggestions(self.lib,self.client,self.run,"method",knowledge="数列极限")
        self.assertEqual(data["examples"],[["夹逼定理","分别求上下界"]])
        self.assertNotIn("私有正文",str(data))
        self.assertNotIn("卡点文字",str(data))
        self.assertNotIn("examples",projects.suggestions(self.lib,self.client,self.run,"knowledge"))
        self.assertNotIn("examples",projects.suggestions(self.lib,self.client,self.run,"method",hint="求导"))

    def test_seen_solution_cannot_supply_personal_method(self):
        from personal_memory.store import Problem
        data=dict(kind="attempt",title="题目",occurred_on=date.today().isoformat(),
                  stage="看过答案",body="我只看了一遍答案",method="换元法",source_id="seen")
        with self.assertRaises(Problem) as err:
            projects.record(self.lib,self.client,self.run,data)
        self.assertEqual(projects.review_notice(err.exception)["status"],"review_stage")
        self.assertTrue(projects.record(self.lib,self.client,self.run,dict(data,method=""))["created"])

    def test_planned_method_is_not_a_personal_attempt(self):
        from personal_memory.store import Problem
        for i,text in enumerate(("同学建议我用这个方法。我还没试。","我准备下周试试这个方法。","我打算明天试。")):
            data=dict(kind="attempt",title="实操",body=text,stage="过程记录",method="控制变量",
                      occurred_on=date.today().isoformat(),source_id=f"idea{i}")
            with self.assertRaises(Problem):
                projects.record(self.lib,self.client,self.run,data)
        data.update(body="我已经试了控制变量。我准备明天试另一种方法。")
        self.assertTrue(projects.record(self.lib,self.client,self.run,data)["created"])

    def test_label_rules_in_backup_and_legacy_default(self):
        from personal_memory import backup
        import json
        self.add(8,method="平铺")
        with self.lib.connection() as db:
            old=backup.snapshot(db)
        self.assertEqual(json.loads(old)["format"],2)
        self.assertNotIn("label_rules",json.loads(old)["projects"][0])
        legacy,_=backup.validate(self.lib,old)
        self.assertEqual(legacy["projects"][0]["label_rules"],"")
        self.rules("方法：平铺、展开陈列")
        with self.lib.connection() as db:
            clear=backup.snapshot(db)
        self.assertEqual(json.loads(clear)["format"],3)
        dst=Library(self.lib.path.parent/"alias_restore.db")
        password="synthetic-label-restore"
        saved=self.lib.dispatch("POST","/backup/export",dict(password=password))
        req=dict(file=saved["file"],password=password)
        preview=dst.dispatch("POST","/backup/preview",req)
        dst.dispatch("POST","/backup/restore",dict(req,confirm=preview["confirm"]))
        hit,=projects.inspect_task(dst,self.task,"展开陈列")["attempts"]
        self.assertEqual(hit["method"],"平铺")

    def test_explicit_conflicts_are_rejected_without_reclassifying(self):
        from personal_memory.store import Problem
        for i,(kind,stage,body) in enumerate([
            ("attempt","独立完成","教练让我先看地面标记，我照做以后就跳对了。"),
            ("attempt","过程记录","演讲里嘉宾说，他每天都自己校对文稿。"),
            ("progress","","作者在文章里写道，我把第一期内容做完了。"),
            ("attempt","看过答案","我试了很多遍，还是卡着，没有看答案。"),
            ("attempt","看过答案","师傅指出电源线接错，我接好后测试成功了。"),
            ("attempt","独立完成","【提示后完成】自行复述一遍。"),
            ("attempt","独立完成","这次我没有做出来。"),
            ("attempt","独立完成","我只看过答案，还没有自己动手。"),
            ("attempt","独立完成","这道题我只看了解析，没自己做。"),
            ("attempt","独立完成","我得看提示才能做对这道题。"),
            ("attempt","过程记录","这题我算到一半了，这条别记了。"),
            ("progress","","这次先别存到拾忆里。"),
            ("material","","这是替同事买的，他更喜欢暖色。"),
            ("attempt","过程记录","你觉得我适合参加吗？")]):
            with self.subTest(body=body),self.assertRaises(Problem):
                data=dict(kind=kind,source_id=str(i),title="测试",body=body,occurred_on="2026-01-01")
                if stage:
                    data["stage"]=stage
                projects.record(self.lib,self.client,self.run,data)
        self.assertFalse(projects.inspect_task(self.lib,self.task,"")["entries"])

    def test_real_attempts_and_external_sources_remain_writable(self):
        for i,(kind,stage,body) in enumerate([
            ("attempt","独立完成","我没看提示，自己独立做对了。"),
            ("attempt","看过答案","这次只读了完整的参考代码，还未动手。"),
            ("attempt","提示后完成","老师点出错误，我改完之后通过了测试。"),
            ("attempt","独立完成","昨天老师教过我。今天没求助，自己独立做完了。"),
            ("attempt","独立完成","上次只看过答案，今天没看提示独立做对了。"),
            ("attempt","独立完成","这次做完了再看答案，只看了最后的结果。"),
            ("material","","区别记忆和理解是教材的重点。"),
            ("attempt","仍有疑问","我算到这一步后就卡住了，应该怎么办？"),
            ("material","","采访里嘉宾说，他自己写了一份计划。"),
            ("material","","这份人物访谈提到她喜欢暖色，这影响了她的构图。")]):
            data=dict(kind=kind,source_id=str(i),title="测试",body=body,occurred_on="2026-01-01")
            if stage:
                data["stage"]=stage
            projects.record(self.lib,self.client,self.run,data)
        self.assertEqual(len(projects.inspect_task(self.lib,self.task,"")["entries"]),10)

    def test_generic_title_does_not_collapse_different_problems(self):
        for body in ("上界需要先估计绝对值","先乘以分母的共轭式"):
            self.add(1,title="课堂练习第1题",family="",body=body)
        self.assertEqual(len(self.find()),2)

    def test_same_day_and_viewing_a_solution_do_not_clear_a_gap(self):
        gap=self.add(10,"提示后完成",gap="漏掉绝对值")
        self.add(10)
        self.add(4)
        self.add(4,title="同日重试")
        self.add(2,"看过答案")
        r,=self.find()
        self.assertEqual(r["stage"],"独立完成")
        self.assertEqual(r["practice"]["independent_days"],1)
        self.assertTrue(r["practice"]["needs_review"])
        self.assertEqual(r["practice"]["prior_gap"],"漏掉绝对值")
        self.assertEqual(r["practice"]["evidence_id"],gap)
        self.assertEqual(self.find("绝对值")[0]["id"],r["id"])

    def test_second_day_demotes_old_gap_and_new_difficulty_reopens_it(self):
        self.add(10,"仍有疑问",gap="端点符号")
        self.add(6)
        self.add(2)
        self.add(14,"仍有疑问",gap="晚录入的旧题")
        r,=self.find()
        self.assertFalse(r["practice"]["needs_review"])
        self.assertNotIn("端点符号",str(r))
        self.assertFalse(self.find("端点符号"))
        self.add(1,"仍有疑问",gap="换序遗漏")
        r,=self.find()
        self.assertTrue(r["practice"]["needs_review"])
        self.assertEqual(r["practice"]["independent_days"],0)
        self.assertEqual(r["gap"],"换序遗漏")

    def test_no_credit_from_other_tasks_methods_or_excluded_rows(self):
        self.add(20,"提示后完成",gap="次序反了")
        self.add(5)
        self.add(3,task_id=self.new_task())
        self.add(3,review="archive")
        self.add(4,review="resolved")
        self.add(-1)
        self.add(1,method="单调有界")
        r,=self.find("夹逼")
        self.assertEqual(r["practice"]["independent_days"],1)
        self.assertTrue(r["practice"]["needs_review"])
        self.assertEqual(r["practice"]["prior_gap"],"次序反了")

    def test_stale_success_is_not_a_claim_of_current_ability(self):
        self.add(210)
        self.add(190)
        r,=self.find()
        self.assertEqual(r["practice"]["independent_days"],2)
        self.assertTrue(r["practice"]["needs_review"])

    def test_search_by_facet_excludes_incidental_mentions(self):
        ident=self.add(5)
        self.add(1,method="单调有界",body="这里不需要夹逼")
        hits=self.find("数列极限",facets={"method":"夹逼","ability":"估计误差"})
        self.assertEqual([ident],[r["id"] for r in hits])
        self.assertFalse(self.find("数列极限",facets={"ability":"检查前提"}))

    def test_pending_gap_wins_a_close_tie_with_routine_questions(self):
        wanted=self.add(14,"仍有疑问",gap="缺少放缩依据")
        self.add(3,family="另一题型")
        self.add(4,family="已会题型")
        rows=self.find()
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]["id"],wanted)

    def test_repeated_attempts_cannot_exhaust_the_search_budget(self):
        wanted=self.add(30,"仍有疑问",gap="缺少放缩依据",family="另一题型")
        head=self.add(12)
        # Newer solution views must not hide either the real attempt or another family.
        with self.lib.connection(write=True) as db:
            header=projects.task(db,self.task)
            for i in range(170):
                projects.save_entry(db,projects.OWNER,header,dict(
                    kind="attempt",title="重复练习 "+str(i),body="数列极限",
                    knowledge="数列极限",ability="估计误差",method="夹逼",family="有界因子与无穷小",
                    stage="看过答案",occurred_on=date.today().isoformat()))
        self.assertEqual([x["id"] for x in self.find()],[wanted,head])

    def test_review_metadata_survives_restore_and_can_be_rebuilt(self):
        self.add(6,"仍有疑问",gap="端点判断")
        self.add(2)
        with self.lib.connection(write=True) as db:
            db.execute("DROP TABLE project_groups")
        self.lib=Library(self.lib.path)
        self.assertEqual(self.find()[0]["practice"]["prior_gap"],"端点判断")
        password="task-suite-only-passphrase"
        export=self.lib.dispatch("POST","/backup/export",dict(password=password))
        dst=Library(self.lib.path.parent/"restore.db")
        preview=dst.dispatch("POST","/backup/preview",dict(file=export["file"],password=password))
        dst.dispatch("POST","/backup/restore",dict(file=export["file"],password=password,confirm=preview["confirm"]))
        restored=projects.inspect_task(dst,self.task,"夹逼")
        self.assertEqual(restored["attempts"][0]["practice"]["prior_gap"],"端点判断")
