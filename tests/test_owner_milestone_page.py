from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from personal_memory.store import Problem
from personal_memory.workspace import Library


class OwnerMilestonePage(unittest.TestCase):
    def test_page_and_summary_share_the_same_eligible_rows(self):
        with TemporaryDirectory() as root:
            library = Library(Path(root) / "fixture.db")
            task = library.dispatch("POST", "/projects", dict(title="合成任务", goal="核对证据"))["id"]
            other = library.dispatch("POST", "/projects", dict(title="另一任务", goal="单独查询"))["id"]
            day = date.today()

            def milestone(title, due_on, body="原正文哨兵", state="planned", **fields):
                row = dict(task_id=task, kind="milestone", occurred_on=day.isoformat(), title=title,
                           body=body, milestone_state=state, due_on=due_on)
                return library.dispatch("POST", "/projects/entry", dict(row, **fields))["id"]

            expected = [milestone("编号 "+str(n), f"2030-01-{n:02}") for n in range(1,6)]
            confirmed = milestone("已完成", "2030-01-06", "检查记录\n\n【完成依据】\n正文证据哨兵", "done")
            suggested = milestone("未采纳", "2029-01-01", "【AI 建议】\n不纳入阶段", "active")
            milestone("未来", "2030-01-01", occurred_on=(day+timedelta(days=1)).isoformat())
            milestone("另一任务", "2030-01-01", task_id=other)

            def page(offset):
                return library.dispatch("POST", "/projects/milestone-page", {"task_id":task,"offset":offset})

            first,second = page(0),page(4)
            self.assertEqual(first["progress"],dict(total=6,confirmed=1,unverified=0,percent=17))
            self.assertEqual(first["progress"],second["progress"])
            self.assertEqual((first["next_offset"],second["next_offset"]),(4,None))
            self.assertEqual([r["id"] for r in first["milestones"]+second["milestones"]],expected+[confirmed])
            self.assertTrue(second["milestones"][-1]["confirmed"])
            self.assertNotIn("哨兵",str(first)+str(second))
            view = library.dispatch("POST", "/projects/view", {"task_id":task})
            self.assertNotIn(suggested, [row["id"] for row in view["milestones"]])
            self.assertIn(suggested, [row["id"] for row in view["entries"]])
            self.assertFalse(page(99)["milestones"])
            for bad in (-1,True,"4",100001):
                with self.assertRaises(Problem):
                    page(bad)
