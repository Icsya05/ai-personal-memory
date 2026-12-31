import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from personal_memory.workspace import Library, OWNER
from personal_memory import projects

class MilestoneConsistency(unittest.TestCase):
    def test_current_milestone_list_matches_progress_and_paginates(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/"test.db")
            task=lib.dispatch("POST","/projects",dict(title="样例",goal="验证"))["id"]
            today=date.today()
            for i in range(23):
                lib.dispatch("POST","/projects/entry",dict(task_id=task,kind="milestone",
                    title=str(i),body="阶段标准",milestone_state="planned",
                    occurred_on=(today+timedelta(days=1 if i==0 else 0)).isoformat()))
            with lib.connection() as db:
                stats=projects.milestone_progress(db,task)
            first=projects.list_milestones(lib,OWNER,task)
            second=projects.list_milestones(lib,OWNER,task,first["next_offset"])
            rows=first["milestones"]+second["milestones"]
            self.assertEqual(stats["total"],22)
            self.assertEqual(len(rows),stats["total"])
            self.assertNotIn("0",[r["title"] for r in rows])
            self.assertIsNone(second["next_offset"])
