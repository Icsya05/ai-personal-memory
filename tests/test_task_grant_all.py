import tempfile,unittest
from pathlib import Path
from personal_memory.workspace import Library
from personal_memory import projects
from personal_memory.store import Problem
class AllTaskGrant(unittest.TestCase):
    def test_explicit_all_task_grant_covers_current_and_future_revoke(self):
        with tempfile.TemporaryDirectory() as folder:
            lib=Library(Path(folder)/"fake.db")
            def task(title):return lib.dispatch("POST","/projects",dict(title=title,goal="Synthetic",readers=[]))["id"]
            first=task("Existing")
            g=lib.grant(dict(name="All tasks",role="writer",scope="all_self",task_access=True))
            token=g["config"]["env"]["MEMORY_TOKEN"];client=lib.authorize(token)
            run=projects.open_task(lib,client,first)["run_id"]
            second=task("Future")
            with lib.connection() as db:self.assertEqual({r["id"] for r in projects.listing(db,client)},{first,second})
            lib.dispatch("POST","/connections/"+g["id"]+"/tasks",{"enabled":False})
            with self.assertRaises(Problem):projects.recall(lib,client,run,"Synthetic")
            with lib.connection() as db:self.assertEqual(projects.listing(db,lib.authorize(token)),[])
