import tempfile
import unittest
from pathlib import Path
from datetime import date
from personal_memory.workspace import Library
from personal_memory.store import Problem

class MilestoneEvidence(unittest.TestCase):
    def test_progress_only_counts_confirmed_completion(self):
        with tempfile.TemporaryDirectory() as folder:
            lib=Library(Path(folder)/"synthetic.db")
            ident=lib.dispatch("POST","/projects",{"title":"Synthetic work","goal":"Learn pottery","readers":[]})["id"]
            def add(title,body,state):
                return lib.dispatch("POST","/projects/entry",dict(task_id=ident,kind="milestone",title=title,body=body,occurred_on=date.today().isoformat(),milestone_state=state))
            with self.assertRaises(Problem):
                add("Guess","Only a plan","done")
            old=add("Legacy stage","Unverified legacy evidence","planned")["id"]
            # Simulate a record created by an earlier client; do not rewrite history.
            with lib.connection(write=True) as db:
                db.execute("UPDATE project_entries SET milestone_state='done' WHERE id=?",(old,))
            confirmed=add("Verified stage","Goal\n\n【完成依据】\nActual finished sample","done")["id"]
            add("Still working","No result","active")
            state=lib.dispatch("GET","/state",{})["projects"][0]["milestone_progress"]
            self.assertEqual(state,dict(total=3,confirmed=1,unverified=1,percent=33))
            detail=lib.dispatch("POST","/projects/view",{"task_id":ident,"query":""})
            self.assertEqual(detail["milestone_progress"],state)
            row=lib.dispatch("POST","/projects/read",{"task_id":ident,"id":confirmed})
            self.assertEqual(row["milestone_state"],"done")
