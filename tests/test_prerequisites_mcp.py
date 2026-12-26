"""Exercise condition evidence through the registered stdio MCP interface."""
import asyncio
from datetime import date, timedelta
from importlib.util import find_spec
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from benchmarks.prerequisites import CASES, encode
from personal_memory.workspace import Library


@unittest.skipUnless(find_spec("mcp"), "optional MCP client is unavailable")
class PrerequisiteMCPTests(unittest.TestCase):
    def test_conditions_and_same_mode_retests_from_stdio_client(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with TemporaryDirectory() as temp:
            database = Path(temp) / "fictional.db"
            library = Library(database)
            connection = library.grant(dict(name="合成家教", role="writer", scope="selected"))
            token = connection["config"]["env"]["MEMORY_TOKEN"]
            client = library.authorize(token)
            app = client["app"]

            def add(task, label, age, stage, ability, gap=""):
                return library.dispatch("POST", "/projects/entry", dict(
                    task_id=task, title="旧练习", kind="attempt", body="合成作答",
                    knowledge=label, stage=stage, gap=gap, ability=ability,
                    occurred_on=str(date.today()-timedelta(days=age))))["id"]

            trials = []
            peers = {"限时口述":"书面作答", "限时口试":"笔试", "口述":"限时书面作答"}
            for i, case in enumerate(CASES):
                _, query, _, left, _, _, _ = case
                label = left[0]
                oral, written = list(peers.items())[i % len(peers)]
                for kind in ("distinct", "same", "unknown"):
                    if kind == "unknown" and i != 0:
                        continue
                    task = library.dispatch("POST", "/projects", dict(
                        title="合成练习", goal="自己做", readers=[app]))["id"]
                    concern = add(task, label, 7, "提示后完成", oral, "忘了这个步骤")
                    # A viewed solution isn't evidence of a later independent attempt.
                    add(task, label, 1, "看过答案", written)
                    ability = {"distinct":written, "same":oral, "unknown":""}[kind]
                    completed = add(task, label, 2, "独立完成", ability)
                    trials.append((task, query, label, kind, concern, completed, oral, written))

            async def check():
                root = Path(__file__).resolve().parents[1]
                env = {"MEMORY_TOKEN":token, "PYTHONPATH":os.environ.get("PYTHONPATH", "")}
                server = StdioServerParameters(command=sys.executable, cwd=root, env=env,
                    args=["-X", "utf8", str(root/"memory_mcp.py"), str(database)])
                async with stdio_client(server) as (reader, writer):
                    async with ClientSession(reader, writer) as session:
                        await session.initialize()

                        async def call(name, **kwargs):
                            reply = await session.call_tool(name, kwargs)
                            self.assertFalse(reply.isError, reply.content)
                            return json.loads(reply.content[0].text)

                        for task, query, label, kind, concern, completed, oral, written in trials:
                            with self.subTest(query=query, kind=kind):
                                opened = await call("task_open", task_id=task)
                                recalled = await call("task_recall", run_id=opened["run_id"],
                                                      query=query, purpose="explain")
                                refs = recalled["prerequisites"]
                                self.assertLessEqual(len(encode(recalled)), 1200)
                                self.assertEqual([r["id"] for r in refs],
                                    [concern, completed] if kind=="distinct" else [concern])
                                self.assertEqual(refs[0]["ability"], oral)
                                self.assertIn("提示后完成", refs[0]["observation"])
                                latest = str(date.today()-timedelta(days=2))
                                if kind=="same":
                                    self.assertIn(latest, refs[0]["observation"])
                                else:
                                    self.assertNotIn(latest, refs[0]["observation"])
                                if kind == "distinct":
                                    self.assertEqual(refs[1]["ability"], written)
                                    self.assertEqual(refs[1]["knowledge"], label)
                                    self.assertEqual(refs[1]["source"], "task")
                                    self.assertEqual(refs[1]["occurred_on"], latest)
                                    self.assertIn("独立完成", refs[1]["observation"])
                                    original = await call("task_read", run_id=opened["run_id"],
                                                          material_id=refs[1]["id"])
                                    self.assertIn("合成作答", encode(original))

            asyncio.run(check())
