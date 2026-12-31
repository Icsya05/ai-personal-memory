"""Real stdio MCP: explicitly linked writes must be atomic and app-scoped."""
import asyncio
import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from personal_memory.workspace import Library


class RememberTaskLinkMCP(unittest.TestCase):
    def test_link_replay_scope_and_rollback(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        with TemporaryDirectory() as folder:
            db=Path(folder)/"fixture.sqlite3"
            lib=Library(db)
            def grant(name,role):
                return lib.grant(dict(name=name,role=role,scope="all_self",task_access=True))
            writer=grant("Fixture writer","writer")
            other=grant("Fixture other","writer")
            reader=grant("Fixture reader","reader")
            task=lib.dispatch("POST","/projects",dict(title="Fictional course",goal="Practice"))["id"]
            root=Path(__file__).resolve().parents[1]
            async def run(grant, callback):
                server=StdioServerParameters(command=sys.executable,cwd=root,
                    env={"MEMORY_TOKEN":grant["config"]["env"]["MEMORY_TOKEN"]},
                    args=["-X","utf8",str(root/"memory_mcp.py"),str(db)])
                async with stdio_client(server) as (r,w):
                    async with ClientSession(r,w) as session:
                        await session.initialize()
                        async def call(name, error=False, **args):
                            reply=await session.call_tool(name,args)
                            self.assertEqual(bool(reply.isError),error,reply.content)
                            return None if error else json.loads(reply.content[0].text)
                        return await callback(call)
            payload=dict(source_id="fixture-memory",text="I attempted the exercise with a hint.",
                topic="Fictional exercise",occurred_on=date.today().isoformat(),subject="self",kind="exercise")
            async def write(call):
                opened=await call("task_open",task_id=task)
                run_id=opened["run_id"]
                first=await call("remember",**payload,run_id=run_id)
                self.assertTrue(first["created"])
                self.assertTrue(first["task_link"]["created"])
                replay=await call("remember",**payload,run_id=run_id)
                self.assertFalse(replay["created"])
                self.assertFalse(replay["task_link"]["created"])
                self.assertEqual(first["id"],replay["id"])
                existing=await call("task_add",run_id=run_id,source_id="existing-link",kind="link",
                    occurred_on=date.today().isoformat(),ref_id=first["id"],ref_version=first["version"])
                self.assertFalse(existing["created"])
                # A future-dated memory is not eligible for current task links. The
                # insert happens first, so this also checks transaction rollback.
                await call("remember",error=True,**dict(payload,source_id="future",
                    occurred_on=(date.today()+timedelta(days=2)).isoformat()),run_id=run_id)
                await call("remember",error=True,**dict(payload,source_id="bad-run"),run_id="Rmissing")
                await call("remember",error=True,**dict(payload,source_id="other-subject",subject="other"),run_id=run_id)
                return run_id
            run_id=asyncio.run(run(writer,write))
            async def unauthorized(call):
                await call("remember",error=True,**dict(payload,source_id="foreign-run"),run_id=run_id)
            asyncio.run(run(other,unauthorized))
            asyncio.run(run(reader,unauthorized))
            with lib.connection() as c:
                self.assertEqual(c.execute("SELECT count(*) FROM memories").fetchone()[0],1)
                self.assertEqual(c.execute("SELECT count(*) FROM project_entries WHERE kind='link'").fetchone()[0],1)


if __name__=="__main__":
    unittest.main()
