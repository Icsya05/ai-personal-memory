"""Desktop half of the separately opted-in encrypted task channel."""
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from personal_memory.workspace import Library
from personal_memory import projects,backup
from personal_memory.store import Problem


class TaskCloud(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pc=Library(Path(tmp.name)/"pc.db")
        self.new=Library(Path(tmp.name)/"new.db")
        grant=self.pc.grant(dict(name="exam",role="writer",scope="selected"))
        self.client=self.pc.authorize(grant["config"]["env"]["MEMORY_TOKEN"])
        self.task=self.pc.dispatch("POST","/projects",dict(title="备赛",goal="目标",readers=[grant["id"]]))
        self.run=projects.open_task(self.pc,self.client,self.task["id"])["run_id"]
        self.record=dict(kind="attempt",title="第一题",method="夹挤定理",body="实际做法",source_id="private-source",
                         occurred_on="2026-01-01",stage="仍有疑问")
        self.item=projects.record(self.pc,self.client,self.run,self.record)
        self.settings=dict(generation="one",key="synthetic",taskEnabled=True)
        stub=patch("personal_memory.cloud.session",return_value=self.settings)
        stub.start()
        self.addCleanup(stub.stop)

    def read(self,lib):
        return lib.dispatch("GET","/cloud/tasks",{})

    def links(self,lib):
        return lib.dispatch("GET","/cloud/tasklinks",{})

    def receive_links(self,lib,state,rows):
        return lib.dispatch("POST","/cloud/tasklinkcommit",dict(rows=rows,stamp=state["stamp"],
            generation="one",rev=state["rev"]+1,expected=state["rev"],base={}))

    def send(self,lib,data):
        return lib.dispatch("POST","/cloud/taskcommit",dict(data,generation="one",rev=1,base={}))

    def test_link_only_material_reference_is_synced_without_file_bytes(self):
        url="https://example.com/book.zip"
        edition="v1 sha256:"+"a"*64
        item=self.pc.dispatch("POST","/projects/entry",dict(task_id=self.task["id"],kind="material",title="远程教材",body="远程资料引用：使用时按需下载原文件。",source=url,edition=edition,occurred_on="2026-01-01"))
        data=self.read(self.pc)
        projected=next(x for x in data["rows"] if x["id"]==item["id"])
        self.assertEqual(projected["source"],url)
        self.assertEqual(projected["edition"],edition)
        self.assertNotIn("file",projected)
        self.assertNotIn("path",projected)
        self.send(self.new,dict(self.read(self.new),rows=data["rows"]))
        copied=self.new.dispatch("POST","/projects/read",dict(task_id=self.task["id"],id=item["id"]))
        self.assertEqual(copied["source"],url)
        self.assertEqual(copied["edition"],edition)
        self.assertEqual(copied["body"],"远程资料引用：使用时按需下载原文件。")
        self.assertFalse((self.new.vault.home/"material-files").exists())

    def test_old_restore_requires_full_task_read(self):
        with self.new.connection() as db:
            old=backup.validate(self.new,backup.snapshot(db))[0]
        state=self.read(self.pc)
        self.send(self.pc,state)
        with self.pc.connection(write=True) as db:
            backup.apply_snapshot(self.pc,db,old)
        after=self.read(self.pc)
        self.assertGreater(after["stamp"],state["stamp"])
        self.assertEqual(after["rev"],1)
        self.assertIsNone(after["base"])
        self.assertFalse(after["rows"])

    def test_milestones_and_dated_sources_survive_restore_and_sync(self):
        from datetime import date
        today=date.today().isoformat()
        def add(key,kind,**details):
            return projects.record(self.pc,self.client,self.run,
                dict(kind=kind,source_id=key,title=key,occurred_on=today,body=("区间连续性"+("\n\n【完成依据】\n合成测试已完成" if details.get("milestone_state")=="done" else "")),**details))["id"]
        first=add("预赛","milestone",milestone_state="active",due_on="2028-01-01")
        add("一轮","milestone",milestone_state="done")
        old=add("往届","material",source="旧大纲",valid_until="2021-12-31")
        new=add("本届","material",source="大纲",edition="当期",valid_until=today)
        ctx=projects.open_task(self.pc,self.client,self.task["id"])
        self.assertEqual([m["id"] for m in ctx["milestones"]],[first])
        self.assertIsNone(ctx["progress"])
        self.assertEqual([m["id"] for m in ctx["materials"]],[new])
        self.assertEqual(projects.recall(self.pc,self.client,self.run,"区间连续性")["materials"][0]["edition"],"当期")
        self.assertEqual(projects.read_material(self.pc,self.client,self.run,new,"1.1")["valid_until"],today)
        with self.assertRaises(Problem):
            projects.open_task(self.pc,self.client,self.task["id"],old)
        with self.assertRaises(Problem):
            projects.read_material(self.pc,self.client,self.run,old,"1.1")
        for key,kind,detail in [("错","milestone",dict(edition="一")),("错","material",dict(due_on=today)),
                ("错","attempt",dict(valid_until=today)),("错","material",dict(valid_until="2026-02-29")),
                ("错","milestone",dict(milestone_state="unknown"))]:
            with self.assertRaises(Problem):
                add(key,kind,**detail)
        self.send(self.new,dict(self.read(self.new),rows=self.read(self.pc)["rows"]))
        with self.new.connection(write=True) as db:
            clear=backup.snapshot(db)
            restored=backup.validate(self.new,clear)[0]
            self.assertEqual(restored["format"],5)
            backup.apply_snapshot(self.new,db,restored)
            self.assertEqual(clear,backup.snapshot(db))
        view=projects.inspect_task(self.new,self.task["id"],"")
        self.assertIn(old,[e["id"] for e in view["entries"]])
        self.assertEqual(view["milestones"][0]["due_on"],"2028-01-01")

    def test_ability_timeline_requires_independent_evidence_and_same_scope(self):
        from datetime import date,timedelta
        def log(day,stage,knowledge="极限",gap="",review="normal"):
            return self.pc.dispatch("POST","/projects/entry",dict(task_id=self.task["id"],kind="attempt",stage=stage,
                title="验证条件",body="过程",ability="识别前提",knowledge=knowledge,review=review,gap=gap,
                occurred_on=(date.today()+timedelta(days=day)).isoformat()))
        def timeline():
            return projects.open_task(self.pc,self.client,self.task["id"])["ability_changes"][0]
        first=log(-4,"提示后完成",gap="漏了正性")
        log(-4,"独立完成")
        log(-3,"看过答案")
        log(-3,"独立完成","积分")
        log(-3,"独立完成",review="archive")
        log(1,"独立完成")
        self.assertEqual(timeline()["independent_days"],0)
        self.assertEqual(timeline()["evidence_id"],first["id"])
        log(-2,"独立完成")
        log(-2,"独立完成")
        self.assertEqual(timeline()["independent_days"],1)
        last=log(-1,"独立完成")
        self.assertEqual(timeline()["latest_id"],last["id"])
        self.assertEqual(timeline()["independent_days"],2)
        self.assertFalse(projects.recall(self.pc,self.client,self.run,"摄影")["ability_changes"])
        log(0,"仍有疑问")
        self.assertEqual(timeline()["independent_days"],0)

    def test_optional_date_is_shared_not_a_reminder(self):
        changed=self.pc.dispatch("PATCH","/projects",dict(self.task,target_on="2027-05-01"))
        with self.assertRaises(Problem):
            self.pc.dispatch("PATCH","/projects",dict(changed,target_on="2027-02-30"))
        self.assertEqual(projects.open_task(self.pc,self.client,self.task["id"])["task"]["target_on"],"2027-05-01")
        data=self.read(self.new)
        data["rows"]=self.read(self.pc)["rows"]
        self.send(self.new,data)
        with self.new.connection() as db:
            restored=backup.validate(self.new,backup.snapshot(db))[0]
        self.assertEqual(restored["format"],4)
        self.assertEqual(restored["projects"][0]["target_on"],"2027-05-01")

    def test_resume_point_roundtrips_and_never_becomes_attempt(self):
        msg=dict(source_id="progress1",kind="progress",title="进度",body="已经做完前两节",
                 next_step="下次从边界判断开始",occurred_on="2026-01-01")
        projects.record(self.pc,self.client,self.run,msg)
        self.assertIn("边界判断",projects.open_task(self.pc,self.client,self.task["id"])["progress"]["next_step"])
        data=self.read(self.new)
        data["rows"]=self.read(self.pc)["rows"]
        self.send(self.new,data)
        with self.new.connection() as db:
            restored=backup.validate(self.new,backup.snapshot(db))[0]
        self.assertEqual(restored["format"],4)
        self.assertEqual([r["next_step"] for r in restored["project_entries"] if r["kind"]=="progress"],[msg["next_step"]])
        with self.assertRaises(Problem):
            projects.record(self.pc,self.client,self.run,dict(self.record,next_step="不允许"))
        with self.assertRaises(Problem):
            projects.record(self.pc,self.client,self.run,dict(msg,source_id="progress2",next_step="请不要记录"))

    def test_scoped_and_atomic(self):
        self.settings["taskEnabled"]=False
        with self.assertRaises(Problem):
            self.read(self.pc)
        self.settings["taskEnabled"]=True
        data=self.read(self.pc)
        self.assertEqual(len(data["rows"]),2)
        for secret in (self.run,"private-source",self.client["app"],"readers","ref_id"):
            self.assertNotIn(secret,str(data))
        target=self.read(self.new)
        target["rows"]=data["rows"]
        self.assertTrue(self.send(self.new,target)["ok"])
        self.assertFalse(projects.inspect_task(self.new,self.task["id"],"")["task"]["readers"])
        self.assertEqual(projects.inspect_task(self.new,self.task["id"],"夹逼法")["attempts"][0]["id"],self.item["id"])
        self.assertFalse(self.send(self.new,target)["ok"])
        self.assertTrue(self.send(self.pc,data)["ok"])
        self.assertFalse(projects.record(self.pc,self.client,self.run,self.record)["created"])
        self.assertNotIn("private-source",str(self.read(self.pc)))

    def test_sync_link_ids_only_preserve_local_permissions_and_do_not_leak(self):
        raw=self.pc.dispatch("POST","/memories",dict(kind="experience",topic="本人",text="单独授权",subject="self",
            occurred_on="2026-01-02",readers=[self.client["app"]]))
        self.pc.dispatch("POST","/projects/entry",dict(task_id=self.task["id"],kind="link",ref_id=raw["id"],occurred_on="2026-01-02"))
        state=self.read(self.pc)
        self.assertNotIn(raw["id"],str(state))
        link=next(r for r in self.links(self.pc)["rows"] if r.get("kind")=="link")
        self.assertEqual(link["ref_id"],raw["id"])
        self.assertEqual(set(link),{"id","kind","task_id","ref_id","occurred_on","updated_at"})
        self.assertNotIn("单独授权",str(state))
        self.assertNotIn(self.client["app"],str(state))
        entry=next(r for r in state["rows"] if r.get("task_id"))
        entry.update(body="新内容",method="二分查找")
        self.assertTrue(self.send(self.pc,state)["ok"])
        self.assertIn("新内容",str(projects.recall(self.pc,self.client,self.run,"折半查找")))
        self.assertEqual(len(projects.inspect_task(self.pc,self.task["id"],"")["linked"]),1)
        current=self.read(self.pc)
        current["rows"]=[]
        self.send(self.pc,current)
        with self.assertRaises(Problem):
            projects.recall(self.pc,self.client,self.run,"题")
        self.assertEqual(len(self.pc.list(projects.OWNER)),1)

    def test_link_before_memory_backup_reverse_and_unlink(self):
        from personal_memory import cloud
        other=self.pc.dispatch("POST","/projects",dict(title="展览",goal="试走"))
        raw=self.pc.dispatch("POST","/memories",dict(kind="experience",topic="走廊",text="转角偏航",
            subject="self",occurred_on="2026-01-02",readers=[self.client["app"]]))
        attach=dict(kind="link",ref_id=raw["id"],ref_version=1,occurred_on="2026-01-02",source_id="attach")
        with self.assertRaises(Problem):
            projects.record(self.pc,self.client,self.run,dict(attach,ref_version=2))
        with self.assertRaises(Problem):
            projects.record(self.pc,self.client,self.run,dict(attach,ref_version=None))
        one=projects.record(self.pc,self.client,self.run,attach)
        self.assertFalse(projects.record(self.pc,self.client,self.run,attach)["created"])
        self.pc.dispatch("POST","/projects/entry",dict(attach,task_id=other["id"]))
        self.assertEqual(len(self.pc.dispatch("GET","/state",{})["task_links"][raw["id"]]),2)
        rows=self.read(self.pc)["rows"]
        self.assertNotIn("转角偏航",str(rows))
        edges=self.links(self.pc)["rows"]
        self.assertNotIn(raw["id"],str(rows))
        with self.assertRaises(Problem):
            self.send(self.new,dict(self.read(self.new),rows=rows+edges))
        before=self.links(self.new)
        self.assertTrue(self.receive_links(self.new,before,edges)["ok"])
        self.assertFalse(self.receive_links(self.new,before,edges)["ok"])
        self.assertEqual(self.new.dispatch("GET","/state",{})["task_links"],{})
        self.assertEqual(self.links(self.new)["rows"],edges)
        self.send(self.new,dict(self.read(self.new),rows=rows))
        self.assertEqual(self.new.dispatch("GET","/state",{})["task_links"],{})
        with self.new.connection() as db:
            backup.validate(self.new,backup.snapshot(db))
        with self.new.connection(write=True) as db:
            cloud.apply(self.new,db,raw)
        self.assertEqual(set(self.new.dispatch("GET","/state",{})["task_links"][raw["id"]]),{self.task["id"],other["id"]})
        self.assertEqual(projects.inspect_task(self.new,other["id"],"偏航")["linked"][0]["text"],"转角偏航")
        self.assertFalse(self.new.get(raw["id"],projects.OWNER)["readers"])
        self.new.dispatch("DELETE","/projects/entry",dict(task_id=self.task["id"],id=one["id"],version=1))
        self.assertEqual(self.new.dispatch("GET","/state",{})["task_links"][raw["id"]],[other["id"]])
        self.assertIn({"id":"L"+one["id"],"deleted":True},self.links(self.new)["rows"])
        self.assertFalse(projects.inspect_task(self.new,self.task["id"],"偏航")["linked"])
        self.new.edit(raw["id"],dict(version=1),projects.OWNER,delete=True)
        self.assertEqual(self.new.dispatch("GET","/state",{})["task_links"],{})

        self.assertEqual(sum(r.get("deleted",False) for r in self.links(self.new)["rows"]),2)
        with self.assertRaises(Problem):
            self.receive_links(self.new,self.links(self.new),edges)

    def test_encrypted_backup_pending_and_unlinked_generations(self):
        import json
        from tempfile import TemporaryDirectory
        edge=dict(id="L"+"a"*32,task_id=self.task["id"],ref_id="c"*32,kind="link",
                  occurred_on="2025-01-01",updated_at="2025-01-01T00:00:00Z")
        tomb=dict(id="L"+"b"*32,deleted=True)
        self.assertTrue(self.receive_links(self.new,self.links(self.new),[edge,tomb])["ok"])
        with self.new.connection() as db:
            raw=json.loads(backup.snapshot(db))
            self.assertEqual(raw["format"],7)
            raw["associations"]["removed"].append(edge["id"][1:])
            with self.assertRaises(ValueError):
                backup.validate(self.new,backup.dump(raw))
        password="only-synthetic-archive"
        data=self.new.dispatch("POST","/backup/export",dict(password=password))
        data["password"]=password
        with TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/"restored.db")
            preview=lib.dispatch("POST","/backup/preview",data)
            with patch("personal_memory.cloud.session",return_value={}):
                lib.dispatch("POST","/backup/restore",dict(data,confirm=preview["confirm"]))
            self.assertEqual(self.links(lib)["rows"],[edge,tomb])
            self.send(lib,dict(self.read(lib),rows=self.read(self.pc)["rows"]))
            self.assertEqual(self.links(lib)["rows"],[edge,tomb])
            self.assertFalse(lib.dispatch("GET","/state",{})["task_links"])

    def test_task_grant_does_not_expose_unshared_memory_or_link(self):
        raw=self.pc.dispatch("POST","/memories",dict(kind="experience",topic="走廊",text="转角偏航",
            subject="self",occurred_on="2026-01-02"))
        data=dict(kind="link",ref_id=raw["id"],occurred_on="2026-01-02",source_id="attach")
        with self.assertRaises(Problem):
            projects.record(self.pc,self.client,self.run,data)
        link=self.pc.dispatch("POST","/projects/entry",dict(data,task_id=self.task["id"]))
        result=projects.recall(self.pc,self.client,self.run,"偏航")
        for secret in ("转角偏航",raw["id"],link["id"]):
            self.assertNotIn(secret,str(result))

    def test_invalid_or_stale_import_preserves_original(self):
        state=self.read(self.pc)
        state["rows"]=[r for r in state["rows"] if r.get("task_id")]
        with self.assertRaises(Problem):
            self.send(self.pc,state)
        self.assertEqual(len(self.read(self.pc)["rows"]),2)
        self.settings["generation"]="stale"
        with self.assertRaises(Problem):
            self.send(self.pc,dict(state,rows=[]))
