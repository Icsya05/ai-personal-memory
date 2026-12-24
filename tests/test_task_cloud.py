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

    def send(self,lib,data):
        return lib.dispatch("POST","/cloud/taskcommit",dict(data,generation="one",rev=1,base={}))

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

    def test_skip_links_preserve_local_permissions_and_do_not_leak(self):
        raw=self.pc.dispatch("POST","/memories",dict(kind="experience",topic="本人",text="单独授权",subject="self",
            occurred_on="2026-01-02",readers=[self.client["app"]]))
        self.pc.dispatch("POST","/projects/entry",dict(task_id=self.task["id"],kind="link",ref_id=raw["id"],occurred_on="2026-01-02"))
        state=self.read(self.pc)
        self.assertNotIn(raw["id"],str(state))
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

    def test_invalid_or_stale_import_preserves_original(self):
        state=self.read(self.pc)
        state["rows"]=[r for r in state["rows"] if r.get("task_id")]
        with self.assertRaises(Problem):
            self.send(self.pc,state)
        self.assertEqual(len(self.read(self.pc)["rows"]),2)
        self.settings["generation"]="stale"
        with self.assertRaises(Problem):
            self.send(self.pc,dict(state,rows=[]))
