import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from personal_memory.workspace import Library, OWNER
from personal_memory.store import Problem
from personal_memory import projects

DAY="2025-01-01"


class Projects(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.lib=Library(self.folder/"main.db")
        def grant(name,role):
            config=self.lib.grant(dict(name=name,role=role,scope="selected"))["config"]
            return self.lib.authorize(config["env"]["MEMORY_TOKEN"])
        self.writer=grant("教练","writer")
        self.reader=grant("只读","reader")
        self.access=[self.writer["app"],self.reader["app"]]
        self.a=self.new("竞赛")
        self.b=self.new("产品")
        self.run=projects.open_task(self.lib,self.writer,self.a)["run_id"]

    def call(self,verb,route,**kwargs):
        return self.lib.dispatch(verb,"/projects"+route,kwargs)

    def new(self,title):
        return self.call("POST","",title=title,goal="达到目标",readers=self.access)["id"]

    def add(self,project,kind,**extra):
        return self.call("POST","/entry",task_id=project,kind=kind,occurred_on=DAY,**extra)

    def find(self,q="",run=None,client=None):
        return projects.recall(self.lib,client or self.writer,run or self.run,q)

    def test_resume_specific_attempt_without_losing_progress_or_ordinary_memory(self):
        target=self.add(self.a,"attempt",title="先前练习",knowledge="方向导数",method="定义法",
                        body="先代入方向向量",gap="方向未单位化",stage="仍有疑问")
        self.add(self.a,"attempt",title="另一个练习",knowledge="定积分",body="拆区间")
        self.add(self.a,"progress",title="近期进展",body="刚完成积分训练")
        self.add(self.a,"material",title="方向导数讲义",source="教材",body="需要单位向量")
        self.lib.dispatch("POST","/memories",dict(topic="方向导数",text="曾在课堂上接触方向导数",
            kind="experience",subject="self",occurred_on=DAY,readers=self.access))
        result=projects.open_task(self.lib,self.writer,self.a,entry_id=target["id"],entry_version=1)
        self.assertEqual(result["focus"]["id"],target["id"])
        self.assertEqual([r["id"] for r in result["attempts"]],[target["id"]])
        self.assertIn("方向未单位化",str(result["attempts"]))
        self.assertEqual(result["progress"]["title"],"近期进展")
        self.assertIn("需要单位向量",str(result["materials"]))
        self.assertIn("曾在课堂",str(result["supplement"]))
        self.assertNotIn("另一个练习",str(result))

    def test_resume_attempt_brings_relevant_book_alias_page_not_other_task(self):
        target=self.add(self.a,"attempt",title="误差分析",knowledge="数列极限",method="夹挤定理",
                        body="想利用两个界",gap="找不到上界",stage="仍有疑问")
        self.add(self.b,"material",title="另一比赛",source="私有",body="不能看到夹逼定理")
        self.add(self.a,"material",title="分析教材",source="第二章",
                 body="章节简介\f"+"甲"*480+"夹逼定理可以从上下两个方向给出界。")
        for result in (self.find("夹挤定理"),
                       projects.open_task(self.lib,self.writer,self.a,entry_id=target["id"])):
            book,=result["materials"]
            self.assertEqual(book["part"],"2.1")
            self.assertIn("夹逼定理",book["excerpt"])
            self.assertEqual(book["matched_term"],"夹逼定理")
            self.assertNotIn("不能看到",str(result))
            self.assertLessEqual(len(result["attempts"]),2)

    def test_material_alias_lookup_does_not_expand_related_words(self):
        self.add(self.a,"material",title="章节",source="教材",body="二叉树与折半查找")
        self.assertIn("折半查找",str(self.find("二分搜索")["materials"]))
        self.assertFalse(self.find("二分求根法")["materials"])
        self.assertFalse(self.find("查找错误原因")["materials"])
        self.add(self.a,"material",title="教材",source="第三章",body="C# 基础")
        self.assertFalse(self.find("C++")["materials"])

    def test_handoff_revalidates_boundary_scope_and_same_version_snapshot(self):
        today=date.today()
        item=self.call("POST","/entry",task_id=self.a,kind="material",occurred_on=today.isoformat(),
                       valid_until=today.isoformat(),title="讲义",body="第一页哨兵\f"+"第二页🙂"*180,
                       source="原书🙂"*160)
        request=dict(task_id=self.a,task_version=1,entry_id=item["id"],entry_version=1,part="2.1")
        preview=self.call("POST","/handoff",**request)
        self.assertTrue(preview["page_available"])
        self.assertNotIn("第二页",preview["text"])
        checked=self.call("POST","/handoff",**request,stamp=preview["stamp"],include_page=True)
        self.assertIn("第 2 页节选 · 出处：原书",checked["text"])
        self.assertIn("第二页🙂",checked["text"])
        self.assertNotIn("第一页哨兵",checked["text"])
        self.assertLessEqual(len(checked["text"].encode("utf-16-le"))//2,1200)

        def rejected(**overrides):
            with self.assertRaisesRegex(Problem,"重新打开预览"):
                self.call("POST","/handoff",**dict(request,stamp=preview["stamp"],**overrides))

        rejected(task_id=self.b)
        rejected(part="1.1")
        rejected(part="99.1")
        class Tomorrow(date):
            @classmethod
            def today(cls):
                return today+timedelta(days=1)
        with patch.object(projects,"date",Tomorrow):
            rejected()
        with self.lib.connection(write=True) as db:
            db.execute("UPDATE project_entries SET body=? WHERE id=?",("第一页哨兵\f同版同步改变",item["id"]))
        rejected()
        self.call("DELETE","/entry",task_id=self.a,id=item["id"],version=1)
        rejected()

    def test_handoff_progress_and_attempt_condition(self):
        self.call("PATCH","",id=self.a,title="🙂"*100,goal="🙂"*1000,version=1,readers=self.access)
        self.add(self.a,"progress",title="原计划",body="进度正文哨兵",next_step="下一步"+"🙂"*150)
        item=self.add(self.a,"attempt",title="练习"+"🙂"*171,body="题目正文哨兵",
                      approach="完整做法哨兵",method="旧方法哨兵",gap="缺一步"+"🙂"*500,
                      ability="识别前提",stage="看过答案")
        request=dict(task_id=self.a,task_version=2,entry_id=item["id"],entry_version=1)
        preview=self.call("POST","/handoff",**request)
        for label in ("task_open","下一步","当时作答：看过答案","当时卡点：缺一步","根据我的新作答"):
            self.assertIn(label,preview["text"])
        for hidden in ("哨兵","识别前提","独立完成"):
            self.assertNotIn(hidden,preview["text"])
        self.assertLessEqual(len(preview["text"].encode("utf-16-le"))//2,1200)
        self.add(self.a,"progress",title="新计划",body="改进度",next_step="换一个起点")
        with self.assertRaisesRegex(Problem,"重新打开预览"):
            self.call("POST","/handoff",**request,stamp=preview["stamp"])
        updated=self.call("POST","/handoff",**request)
        self.assertIn("换一个起点",updated["text"])
        self.call("PATCH","",id=self.a,title="任务已改",goal="改目标",version=2,readers=[])
        with self.assertRaisesRegex(Problem,"重新打开预览"):
            self.call("POST","/handoff",**request,stamp=updated["stamp"])

    def test_resume_page_rechecks_version_access_and_part(self):
        item=self.add(self.a,"material",title="讲义",body="封面"+"\f"+"甲"*790+"本节重点",source="原书")
        args=dict(entry_id=item["id"],entry_version=1,part="2.2")
        hit=projects.open_task(self.lib,self.reader,self.a,**args)
        self.assertEqual(hit["focus"]["part"],"2.2")
        self.assertIn("本节重点",str(hit["materials"]))
        self.assertNotIn("封面",str(hit))
        with self.assertRaises(Problem):
            projects.open_task(self.lib,self.reader,self.b,**args)
        for bad in ("2.3","1.0","bad"):
            with self.assertRaises(Problem):
                projects.open_task(self.lib,self.reader,self.a,**dict(args,part=bad))
        self.call("PATCH","/entry",task_id=self.a,id=item["id"],version=1,kind="material",
                  title="改版",body="新版讲义",occurred_on=DAY)
        with self.assertRaises(Problem):
            projects.open_task(self.lib,self.reader,self.a,**args)
        self.call("PATCH","",id=self.a,title="竞赛",goal="阶段目标",readers=[],version=1)
        with self.assertRaises(Problem):
            projects.open_task(self.lib,self.reader,self.a,entry_id=item["id"])
        with self.assertRaises(Problem):
            projects.read_material(self.lib,self.reader,hit["run_id"],item["id"],"1.1")

    def test_resume_does_not_revive_archived_or_removed_attempt(self):
        item=self.add(self.a,"attempt",title="旧题",body="原文",review="archive")
        with self.assertRaises(Problem):
            projects.open_task(self.lib,self.writer,self.a,entry_id=item["id"])
        self.call("DELETE","/entry",task_id=self.a,id=item["id"],version=1)
        with self.assertRaises(Problem):
            projects.open_task(self.lib,self.writer,self.a,entry_id=item["id"])

    def test_isolated_task_context(self):
        self.add(self.b,"material",title="考纲",body="闭区间不能串到另一任务")
        self.add(self.a,"progress",title="第一轮",body="复习到第三节")
        self.add(self.a,"attempt",title="中值定理",body="没有检查闭区间",approach="试着直接套公式",
                 gap="遗漏连续性条件",stage="提示后完成")
        self.add(self.a,"material",title="参考教材",source="第六章",body="练习说明。"*350+"闭区间上连续。")
        res=self.find("闭区间")
        self.assertEqual(res["progress"]["title"],"第一轮")
        self.assertEqual(res["attempts"][0]["gap"],"遗漏连续性条件")
        self.assertEqual(res["materials"][0]["source"],"第六章")
        self.assertIn("闭区间",res["materials"][0]["excerpt"])
        self.assertNotIn("不能串",str(res))
        self.assertEqual(self.find("量子引力")["materials"],[])
        self.assertEqual(self.lib.recall(OWNER,dict(query="闭区间"))["evidence"],[])
        self.assertFalse(self.lib.list(OWNER))

    def test_reference_permissions_and_updates(self):
        row=self.lib.dispatch("POST","/memories",dict(topic="函数",text="原来的解题方式",kind="experience",
            subject="self",occurred_on=DAY,readers=[self.writer["app"]]))
        self.add(self.a,"link",ref_id=row["id"])
        self.assertEqual(self.find()["linked"][0]["text"],row["text"])
        other=projects.open_task(self.lib,self.reader,self.a)["run_id"]
        self.assertFalse(self.find(run=other,client=self.reader)["linked"])
        self.lib.edit(row["id"],dict(version=1,text="修订解题方式"),OWNER)
        self.assertEqual(self.find()["linked"][0]["text"],"修订解题方式")
        self.lib.edit(row["id"],dict(version=2),OWNER,delete=True)
        self.assertFalse(self.find()["linked"])

    def test_scope_retries_and_revocation(self):
        event=dict(kind="material",title="经验帖",body="仅代表发帖人看法",source="摘录",occurred_on=DAY,source_id="test")
        first=projects.record(self.lib,self.writer,self.run,event)
        self.assertEqual(first["id"],projects.record(self.lib,self.writer,self.run,event)["id"])
        with self.assertRaises(Problem):
            projects.record(self.lib,self.writer,self.run,dict(event,body="篡改"))
        with self.assertRaises(Problem):
            self.find(client=self.reader)
        other=projects.open_task(self.lib,self.reader,self.a)["run_id"]
        with self.assertRaises(Problem):
            projects.record(self.lib,self.reader,other,event)
        self.call("PATCH","",id=self.a,title="调整",goal="新目标",version=1,readers=[])
        with self.assertRaises(Problem):
            self.find()
        self.assertEqual(len(projects.open_task(self.lib,self.reader,None)["tasks"]),1)

    def test_backup_and_reindex(self):
        self.add(self.a,"material",title="讲义",body="旋转曲面")
        password="new backup for tasks"
        blob=self.lib.dispatch("POST","/backup/export",dict(password=password))
        lib=Library(self.folder/"dest.db")
        req=dict(file=blob["file"],password=password)
        preview=lib.dispatch("POST","/backup/preview",req)
        self.assertEqual(preview["projects"],2)
        lib.dispatch("POST","/backup/restore",dict(req,confirm=preview["confirm"]))
        self.assertTrue(projects.inspect_task(lib,self.a,"旋转曲面")["materials"])
        self.assertFalse(projects.inspect_task(lib,self.a,"")["task"]["readers"])

    def test_task_first_plus_ordinary_recall(self):
        self.add(self.a,"attempt",title="极限练习",body="取对数",stage="看过答案")
        self.add(self.b,"attempt",title="极限练习",body="另一任务的私有记录")
        def ordinary(topic,text,readers,kind="exercise"):
            return self.lib.dispatch("POST","/memories",dict(topic=topic,text=text,kind=kind,subject="self",
                occurred_on=DAY,readers=readers))
        visible=ordinary("课外练习","极限代换",self.access)
        hidden=ordinary("隐藏","极限笔记",[])
        ordinary("教学偏好","讲题时先让我尝试",self.access,"preference")
        unrelated=ordinary("午饭","我爱吃虾",self.access)
        r=projects.recall(self.lib,self.writer,self.run,"极限",purpose="explain")
        self.assertEqual("看过答案",r["attempts"][0]["stage"])
        self.assertIn(visible["id"],str(r["supplement"]))
        self.assertNotIn(hidden["id"],str(r))
        self.assertNotIn(unrelated["id"],str(r))
        self.assertNotIn("另一任务",str(r))
        self.assertIn("先让我尝试",str(r["supplement"]))
        self.add(self.a,"link",ref_id=visible["id"])
        r=self.find("极限")
        self.assertTrue(r["linked"])
        self.assertNotIn(visible["id"],str(r["supplement"]))
        self.assertTrue(self.find("代换")["linked"])
        self.assertIn(visible["id"],str(self.find("代换",run=projects.open_task(
            self.lib,self.writer,self.b)["run_id"])["supplement"]))

    def test_no_silent_loss_or_wrong_route(self):
        bad=[
            dict(kind="material",stage="独立完成",title="参考书",body="课本原文"),
            dict(kind="progress",gap="把尝试误判成了进度",title="复习",body="过程"),
            dict(kind="link",title="复制",body="复制原文",ref_id="invalid"),
            dict(kind="attempt",stage="独立完成",title="记录",body="【看过答案】例题"),
            dict(kind="attempt",stage="尝试中",title="记录",body="推导"),
            dict(kind="attempt",stage="独立完成",title="记录",body="老师提醒我要检查范围才算对"),
            dict(kind="material",title="记录",body="能不能解释这题？"),
            dict(kind="progress",title="拒记",body="这条不要记录"),
        ]
        for entry in bad:
            with self.subTest(entry=entry),self.assertRaises(Problem):
                projects.record(self.lib,self.writer,self.run,dict(entry,source_id="try",occurred_on=DAY))
        for text in ("给同学买的，他喜欢红色","只限今天答疑，简短一些","你猜我会了吗？",
                     "表姐比较偏爱复古色","替室友挑的，她最爱绿色","这是爸爸的需求，他偏好靠窗的座位",
                     "弟弟更中意黑色球鞋"):
            with self.assertRaises(Problem):
                projects.guard_write(text,"preference")
        self.assertFalse(projects.inspect_task(self.lib,self.a,"")["entries"])
        for text in ("我喜欢和朋友一起慢跑","小时候我爱看姐姐唱歌","我一直喜欢给父母做菜"):
            projects.guard_write(text,"preference")

    def test_reclassify_without_stale_results(self):
        row=self.add(self.a,"progress",title="实操",body="卡在求极限")
        self.call("PATCH","/entry",task_id=self.a,id=row["id"],version=1,title="实操",body="卡在求极限",
                  kind="attempt",stage="仍有疑问",occurred_on=DAY)
        r=self.find("想学一道极限题")
        self.assertIsNone(r["progress"])
        self.assertEqual(r["attempts"][0]["stage"],"仍有疑问")
        self.assertFalse(r["history"])
        self.assertFalse(self.lib.list(OWNER))

    def test_page_continuation_is_scoped(self):
        entry=self.add(self.a,"material",title="书",body="甲"*3100+"\f第三章")
        def read(part,run=self.run):
            return projects.read_material(self.lib,self.writer,run,entry["id"],part)
        self.assertEqual(read("1.1")["next_part"],"1.5")
        self.assertEqual(read("1.5")["next_part"],"2.1")
        self.assertEqual(read("2.1")["excerpt"],"第三章")
        with self.assertRaises(Problem):
            read("1.1",projects.open_task(self.lib,self.writer,self.b)["run_id"])

    def test_representative_and_archive(self):
        from datetime import date,timedelta
        def trial(title,age,**changes):
            values=dict(kind="attempt",title=title,body="极限求解",stage="提示后完成",
                        knowledge="函数极限",ability="识别结构",method="换元法",family="同阶替换",
                        occurred_on=(date.today()-timedelta(days=age)).isoformat())
            return self.call("POST","/entry",task_id=self.a,**{**values,**changes})
        trial("旧题",100)
        best=trial("新题",3,stage="独立完成")
        trial("最近看过",1,stage="看过答案")
        trial("另一种考法",8,ability="误差估计")
        trial("过久",1500,family="单独")
        trial("已解决",100,review="resolved",family="已克服")
        trial("长期保留",1700,review="keep",family="留用",method="几何图解")
        self.assertEqual(self.find("几何图解")["attempts"][0]["title"],"长期保留")
        hits=self.find("换元法")["attempts"]
        self.assertEqual({x["title"] for x in hits},{"新题","另一种考法"})
        self.assertEqual(self.find("识别结构")["attempts"][0]["title"],"新题")
        records=projects.inspect_task(self.lib,self.a,"")["entries"]
        self.assertEqual(len(records),7)
        self.assertEqual(sum(bool(x.get("archive_reason")) for x in records),4)
        self.call("DELETE","/entry",task_id=self.a,id=best["id"],version=1)
        self.assertIn("旧题",[x["title"] for x in self.find("换元法")["attempts"]])

    def test_bound_context_and_history(self):
        for i in range(9):
            self.add(self.a,"attempt",title=f"实例{i}",body="极限"+"原文"*1000,gap="难点"*500,method="放缩")
            self.save_extra(i)
        r=self.find("极限")
        self.assertEqual(len(r["attempts"]),2)
        self.assertLessEqual(len(r["attempts"])+len([s for s in r["supplement"] if s["kind"]=="exercise"]),2)
        self.assertLessEqual(len(r["attempts"][0]["excerpt"]),241)
        self.assertLessEqual(len(self.find()["attempts"]),1)
        self.assertEqual(len(projects.inspect_task(self.lib,self.a,"")["entries"]),9)

    def save_extra(self,i):
        self.lib.dispatch("POST","/memories",dict(topic=f"练习{i}",text="极限补充",kind="exercise",
            subject="self",occurred_on=DAY,readers=self.access))

    def test_status_and_page_number(self):
        self.add(self.a,"material",title="教材",body="\f\f相关的内容")
        self.assertEqual("3.1",self.find("相关")["materials"][0]["part"])
        self.call("PATCH","",id=self.a,version=1,status="paused",title="测试",goal="休整")
        with self.assertRaises(Problem):
            projects.record(self.lib,self.writer,self.run,dict(kind="progress",title="暂停中",body="新记录",
                occurred_on=DAY,source_id="new"))

    def test_delete_and_edit(self):
        r=self.add(self.a,"material",title="旧课本",body="不再生效")
        self.call("PATCH","/entry",task_id=self.a,id=r["id"],version=1,title="新课本",body="修订公式",
                  kind="material",occurred_on=DAY)
        self.assertFalse(self.find("不再生效")["materials"])
        self.assertTrue(self.find("修订公式")["materials"])
        with self.assertRaises(Problem):
            self.call("DELETE","/entry",task_id=self.a,id=r["id"],version=1)
        self.call("DELETE","",id=self.a,version=1)
        with self.assertRaises(Problem):
            self.find()
