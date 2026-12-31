"""Actual stdio MCP creation of structured long tasks, not ordinary memories."""
import asyncio
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from personal_memory.workspace import Library

class TaskCreationMCP(unittest.TestCase):
    def test_writer_creates_one_structured_task_with_milestones(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        with TemporaryDirectory() as tmp:
            db=Path(tmp)/"fictional.db"
            lib=Library(db)
            def grant(name,role,scope):
                return lib.grant(dict(name=name,role=role,scope=scope))
            writer=grant("Fixture writer","writer","all_self")
            other=grant("Fixture other","writer","all_self")
            reader=grant("Fixture reader","reader","all_self")
            root=Path(__file__).resolve().parents[1]
            plan=dict(source_id="synthetic-plan-20261230",title="Fictional ceramics course",
                      goal="Learn the three techniques",occurred_on="2026-12-30",
                      milestones=[
                          dict(title="Prepare clay",body="Practice safely",milestone_state="active"),
                          dict(title="Glaze",body="Compare results",milestone_state="planned")])
            async def run(grant,fn):
                server=StdioServerParameters(command=sys.executable,cwd=root,
                    env={"MEMORY_TOKEN":grant["config"]["env"]["MEMORY_TOKEN"]},
                    args=["-X","utf8",str(root/"memory_mcp.py"),str(db)])
                async with stdio_client(server) as (r,w):
                    async with ClientSession(r,w) as session:
                        await session.initialize()
                        async def call(tool,error=False,**kwargs):
                            reply=await session.call_tool(tool,kwargs)
                            self.assertEqual(bool(reply.isError),error,reply.content)
                            if not error: return json.loads(reply.content[0].text)
                        return await fn(session,call)
            async def write(session,call):
                tools=await session.list_tools()
                self.assertIn("task_create",[t.name for t in tools.tools])
                await call("task_create",error=True,**dict(plan,source_id="bad-stage",milestones=[dict(title="Fine",body="Planned",milestone_state="active"),dict(title="Unverified",body="Not evidence",milestone_state="done")]))
                first=await call("task_create",**plan)
                self.assertTrue(first["created"])
                ident=first["task_id"]
                repeat=await call("task_create",**plan)
                self.assertFalse(repeat["created"])
                self.assertEqual(repeat["task_id"],ident)
                await call("task_create",error=True,**dict(plan,goal="Different goal"))
                await call("task_create",error=True,**dict(plan,milestones=[]))
                stages=await call("task_milestones",task_id=ident)
                stage=next(x for x in stages["milestones"] if x["title"]=="Prepare clay")
                await call("task_set_milestone",task_id=ident,entry_id=stage["id"],
                           version=stage["version"],milestone_state="done",error=True)
                changed_stage=await call("task_set_milestone",task_id=ident,entry_id=stage["id"],
                           version=stage["version"],milestone_state="done",evidence="User confirmed successful practice.")
                self.assertEqual(changed_stage["version"],2)
                await call("task_set_milestone",task_id=ident,entry_id=stage["id"],
                           version=stage["version"],milestone_state="planned",error=True)
                self.assertEqual(next(x for x in (await call("task_milestones",task_id=ident))["milestones"] if x["id"]==stage["id"])["milestone_state"],"done")
                opened=await call("task_open",task_id=ident)
                self.assertTrue(opened["run_id"])
                saved=await call("task_add",run_id=opened["run_id"],source_id="fixture-progress",
                    kind="progress",occurred_on="2026-12-30",title="Clay practice",body="Tried one sample.")
                self.assertTrue(saved["created"])
                changed=await call("task_update",task_id=ident,version=1,goal="Learn all three techniques")
                self.assertEqual(changed["version"],2)
                await call("task_update",task_id=ident,version=1,goal="Stale",error=True)
                return ident
            ident=asyncio.run(run(writer,write))
            async def denied(session,call):
                await call("task_open",task_id=ident,error=True)
                await call("task_milestones",task_id=ident,error=True)
                await call("task_update",task_id=ident,version=2,goal="Unauthorized",error=True)
            asyncio.run(run(other,denied))
            async def readonly(session,call):
                self.assertNotIn("task_create",[t.name for t in (await session.list_tools()).tools])
                await call("task_create",error=True,**plan)
            asyncio.run(run(reader,readonly))
            with lib.connection() as c:
                self.assertEqual(c.execute("SELECT count(*) FROM projects").fetchone()[0],1)
                self.assertEqual(c.execute("SELECT count(*) FROM memories").fetchone()[0],0)
                self.assertEqual(c.execute("SELECT count(*) FROM project_entries WHERE task_id=? AND kind='milestone'",(ident,)).fetchone()[0],2)
                self.assertEqual(c.execute("SELECT count(*) FROM project_entries WHERE task_id=? AND kind='progress'",(ident,)).fetchone()[0],1)
                self.assertEqual(c.execute("SELECT goal FROM projects WHERE id=?",(ident,)).fetchone()[0],"Learn all three techniques")

if __name__=="__main__":
    unittest.main()
