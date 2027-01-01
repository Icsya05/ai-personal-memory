"""Exercise current profile writes and expiry through a real MCP stdio client."""
from contextlib import asynccontextmanager
from datetime import date
from importlib.util import find_spec
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from personal_memory import store
from personal_memory.workspace import Library


ROOT=Path(__file__).resolve().parents[1]
BEFORE=date(2026,7,14)
D=date(2026,7,15)
AFTER=date(2026,7,16)
LATER=date(2026,7,17)
TOPIC="天琴备考计划"
FACT="profile.time"
CLOCK_ENTRY="""
from datetime import date
from pathlib import Path
import runpy
import sys

entry,data,clock=sys.argv[1:]
class FixtureDate(date):
    @classmethod
    def today(cls):
        return cls.fromisoformat(Path(clock).read_text(encoding="ascii"))
from personal_memory import context, store
context.date=store.date=FixtureDate
sys.argv=[entry,data]
runpy.run_path(entry,run_name="__main__")
"""


def reference(result):
    return {key:result[key] for key in ("id","version")}


@unittest.skipUnless(find_spec("mcp"),"optional MCP client is unavailable")
class TemporaryProfileMCP(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.lib=Library(self.root/"fixture.db")
        self.set_day(D)
        self.writer=self.grant("主写者","writer")

    def grant(self,name,role):
        return self.lib.grant(dict(name=name,role=role,scope="selected"))

    def set_day(self,day):
        (self.root/"clock").write_text(day.isoformat(),encoding="ascii")

    def write(self,source,text,day,**options):
        return dict(source_id=source,text=text,topic=TOPIC,kind="time",subject="self",
                    fact_key=FACT,occurred_on=day.isoformat(),**options)

    @asynccontextmanager
    async def client(self,grant):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params=StdioServerParameters(command=sys.executable,cwd=ROOT,
            env={"MEMORY_TOKEN":grant["config"]["env"]["MEMORY_TOKEN"]},
            args=["-X","utf8","-c",CLOCK_ENTRY,str(ROOT/"memory_mcp.py"),str(self.lib.path),str(self.root/"clock")])
        async with stdio_client(params) as (receive,send):
            async with ClientSession(receive,send) as session:
                await session.initialize()
                yield session

    async def call(self,session,tool,arguments,error=False):
        result=await session.call_tool(tool,arguments)
        self.assertEqual(result.isError,error,result.content)
        return result.content[0].text if error else json.loads(result.content[0].text)

    async def rows(self,session):
        result=await self.call(session,"check_evidence",dict(topic=TOPIC,required_facts=[FACT]))
        return result["requirements"][0]["evidence"]

    async def recalled(self,session):
        result=await self.call(session,"recall",dict(query=TOPIC,topic=TOPIC,task="plan"))
        return result["evidence"]

    def snapshot(self):
        with self.lib.connection() as db:
            rows=[tuple(row) for row in db.execute("SELECT * FROM memories ORDER BY id")]
            terms=[tuple(row) for row in db.execute("SELECT * FROM memory_terms ORDER BY memory_id,term")]
            readers=[tuple(row) for row in db.execute("SELECT * FROM memory_readers ORDER BY memory_id,app")]
        return rows, terms, readers, self.lib.grants()

    async def test_context_preferences(self):
        reader=self.grant("限定读者","reader")
        async with self.client(self.writer) as w, self.client(reader) as r:
            async def write(source,text,kind="preference",topic=TOPIC,share=True,**extra):
                item=await self.call(w,"remember",dict(source_id=source,topic=topic,text=text,
                    kind=kind,subject="self",occurred_on=BEFORE.isoformat(),**extra))
                if share:
                    self.lib.dispatch("PATCH","/memories/"+item["id"],dict(readers=[reader["id"]],version=item["version"]))
                return item["id"]
            exp=await write("anchor","二分查找每次排除一半候选范围","experience")
            pref=await write("explicit","我希望先讲动机和关键观察，再讲代码")
            await write("hidden","我希望不要表格",share=False)
            await write("other","我希望保留小数",topic="会计")
            await write("old","我希望英文",valid_until=BEFORE.isoformat())
            await self.call(w,"remember",dict(source_id="doc",topic=TOPIC,text="资料原文要求仅用英文",
                            kind="knowledge",subject="self",occurred_on=BEFORE.isoformat()),error=True)
            result=await self.call(r,"recall",dict(query="二分查找",topic=TOPIC,task="explain"))
            self.assertEqual({v["id"] for v in result["evidence"]},{exp,pref})
            self.lib.dispatch("DELETE","/connections/"+reader["id"],{})
            await self.call(r,"recall",dict(query="二分查找",topic=TOPIC),error=True)

    async def test_task_end_revives_only_unreplaced_baseline(self):
        async with self.client(self.writer) as w:
            a=await self.call(w,"remember",self.write("a","每晚一小时",BEFORE))
            b=await self.call(w,"remember",self.write("b","只练十分钟",D))
            t=self.lib.dispatch("POST","/projects",dict(title="备考",goal="复习"))
            self.lib.dispatch("POST","/projects/entry",dict(task_id=t["id"],kind="link",
                              ref_id=b["id"],ref_version=b["version"],occurred_on=D.isoformat()))
            self.lib.dispatch("POST","/projects/memory-retention",dict(memory_id=b["id"],
                              memory_version=b["version"],retention="task_only"))
            self.assertEqual([r["id"] for r in await self.rows(w)],[b["id"]])
            self.lib.dispatch("PATCH","/projects",dict(t,status="done"))
            self.assertEqual([r["id"] for r in await self.rows(w)],[a["id"]])
            self.assertEqual([r["id"] for r in await self.recalled(w)],[a["id"]])

    async def test_temporary_without_replaces_control(self):
        async with self.client(self.writer) as session:
            a=await self.call(session,"remember",self.write("a","天琴备考计划常态每晚一小时",BEFORE))
            b=await self.call(session,"remember",self.write("b","天琴备考计划临时每天十分钟",D,
                                                               valid_until=D.isoformat()))
            self.assertEqual([r["id"] for r in await self.rows(session)],[b["id"]])
            self.assertIn(b["id"],{r["id"] for r in await self.recalled(session)})
            self.set_day(AFTER)
            for evidence in (await self.rows(session),await self.recalled(session)):
                self.assertEqual([(r["id"],r["occurred_on"]) for r in evidence],[(a["id"],BEFORE.isoformat())])

    async def test_ambiguous_combination_leaves_baseline_and_allows_retry(self):
        reader=self.grant("仅可看常态","reader")
        async with self.client(self.writer) as session, self.client(reader) as view:
            a=await self.call(session,"remember",self.write("a","天琴备考计划常态每晚一小时",BEFORE))
            shared=self.lib.dispatch("PATCH","/memories/"+a["id"],
                                     dict(readers=[reader["id"]],version=a["version"]))
            before=self.snapshot()
            payload=self.write("b","天琴备考计划当日只安排十分钟",D,valid_until=D.isoformat(),replaces=reference(shared))
            response=await self.call(session,"remember",payload)
            if response.get("created"):
                today=[r["id"] for r in await self.rows(session)]
                self.set_day(AFTER)
                tomorrow=[r["id"] for r in await self.rows(session)]
                self.fail(f"REGRESSION: ambiguous write created B; D has B={response['id'] in today}; "
                          f"D+1 has A={a['id'] in tomorrow} and B={response['id'] in tomorrow}")
            self.assertEqual(response["status"],"review_replacement")
            self.assertIn("source_id",response["next"])
            self.assertEqual(before,self.snapshot())
            for kind in ("goal","constraint","skill","background","decision"):
                with self.subTest(kind=kind):
                    proposal=await self.call(session,"remember",dict(payload,kind=kind))
                    self.assertEqual(proposal["status"],"review_replacement_kind")
            self.assertEqual(before,self.snapshot())

            del payload["replaces"]
            b=await self.call(session,"remember",payload)
            self.assertTrue(b["created"])
            retry=await self.call(session,"remember",payload)
            self.assertEqual(retry["id"],b["id"])
            self.assertFalse(retry["created"])
            self.assertEqual(len(self.snapshot()[0]),2)
            self.assertEqual([r["id"] for r in await self.rows(session)],[b["id"]])
            self.assertEqual(next(r for r in await self.rows(session) if r["id"]==b["id"])["valid_until"],D.isoformat())
            for evidence in (await self.rows(view),await self.recalled(view)):
                item,=evidence
                self.assertEqual(item["id"],a["id"])
                self.assertEqual(item["version"],shared["version"])
                wire=json.dumps(evidence,ensure_ascii=False)
                self.assertNotIn(b["id"],wire)
                self.assertNotIn(D.isoformat(),wire)
                self.assertNotIn("只安排十分钟",wire)

            self.set_day(AFTER)
            for evidence in (await self.rows(session),await self.recalled(session)):
                self.assertEqual([(r["id"],r["occurred_on"]) for r in evidence],[(a["id"],BEFORE.isoformat())])
            c=await self.call(session,"remember",self.write("c","天琴备考计划已永久改为每晚半小时",AFTER,
                valid_until=AFTER.isoformat(),replaces=reference(shared),replacement_intent="permanent"))
            self.assertEqual([r["id"] for r in await self.rows(session)],[c["id"]])
            self.set_day(LATER)
            self.assertEqual(await self.rows(session),[])
            self.assertEqual(await self.recalled(session),[])
            self.assertEqual(await self.rows(view),[])

    async def rejected_category_then_retry(self,kind):
        reader=self.grant("只看原常态","reader")
        async with self.client(self.writer) as session, self.client(reader) as view:
            a=await self.call(session,"remember",self.write("a","天琴备考计划常态每晚一小时",BEFORE))
            a=self.lib.dispatch("PATCH","/memories/"+a["id"],dict(readers=[reader["id"]],version=a["version"]))
            unchanged=self.snapshot()
            proposal=self.write("b","天琴备考计划当日只安排十分钟",D,
                                valid_until=D.isoformat(),replaces=reference(a))
            if kind is None:
                del proposal["kind"]
            else:
                proposal["kind"]=kind

            rejected=await self.call(session,"remember",proposal)
            if rejected.get("created"):
                self.set_day(AFTER)
                visible=[row["id"] for row in await self.rows(session)]
                self.fail(f"CATEGORY REGRESSION: {kind or 'omitted'} replaced A; D+1 has A={a['id'] in visible}")
            self.assertEqual(rejected["status"],"review_replacement_kind")
            self.assertFalse(rejected["created"])
            self.assertIn("核对原记录的分类",rejected["next"])
            permanent=await self.call(session,"remember",dict(proposal,replacement_intent="permanent"))
            self.assertEqual(permanent,rejected)
            without_date=dict(proposal)
            del without_date["valid_until"]
            self.assertEqual(await self.call(session,"remember",without_date),rejected)
            self.assertEqual(unchanged,self.snapshot())

            correct_kind=dict(proposal,kind="time")
            review=await self.call(session,"remember",correct_kind)
            self.assertEqual(review["status"],"review_replacement")
            self.assertEqual(unchanged,self.snapshot())
            del correct_kind["replaces"]
            b=await self.call(session,"remember",correct_kind)
            self.assertTrue(b["created"])
            retry=await self.call(session,"remember",correct_kind)
            self.assertEqual(retry["id"],b["id"])
            self.assertFalse(retry["created"])
            self.assertEqual(len(self.snapshot()[0]),2)
            self.assertEqual([r["id"] for r in await self.rows(session)],[b["id"]])
            self.assertEqual([r["id"] for r in await self.rows(view)],[a["id"]])
            self.set_day(AFTER)
            for evidence in (await self.rows(session),await self.recalled(session),await self.rows(view)):
                original,=evidence
                self.assertEqual((original["id"],original["occurred_on"],original["version"]),
                                 (a["id"],BEFORE.isoformat(),a["version"]))

    async def test_replacement_category_omitted(self):
        await self.rejected_category_then_retry(None)

    async def test_replacement_category_experience(self):
        await self.rejected_category_then_retry("experience")

    async def test_explicit_and_legacy_replacements_keep_existing_guards(self):
        other=self.grant("另一个写者","writer")
        reader=self.grant("只读","reader")
        today=self.write("new","天琴备考计划的更正",D,valid_until=D.isoformat())
        async with self.client(self.writer) as session, self.client(other) as foreign, self.client(reader) as view:
            initial=await self.call(session,"remember",self.write("a","天琴备考计划的旧安排",BEFORE))
            before=self.snapshot()
            options=dict(replaces=reference(initial),replacement_intent="permanent")
            error=await self.call(session,"remember",dict(today,replacement_intent="permanent"),error=True)
            self.assertIn("旧记录 id 和 version",error)
            error=await self.call(session,"remember",dict(today,**options,fact_key="profile.goal"),error=True)
            self.assertIn("same personal fact and topic",error)
            error=await self.call(session,"remember",dict(today,**options,topic="天琴其他课"),error=True)
            self.assertIn("same personal fact and topic",error)
            error=await self.call(session,"remember",dict(today,**options,occurred_on=AFTER.isoformat(),
                                                          valid_until=AFTER.isoformat()),error=True)
            self.assertIn("日期",error)
            stale=dict(replaces=dict(reference(initial),version=2),replacement_intent="permanent")
            error=await self.call(session,"remember",dict(today,**stale),error=True)
            self.assertIn("has changed",error)
            error=await self.call(foreign,"remember",dict(today,**options),error=True)
            self.assertIn("not found",error)
            foreign_wrong=dict(today,kind="experience",replaces=reference(initial))
            private_error=await self.call(foreign,"remember",foreign_wrong,error=True)
            missing=dict(foreign_wrong,replaces={"id":"0"*32,"version":1})
            missing_error=await self.call(foreign,"remember",missing,error=True)
            self.assertEqual(private_error,missing_error)
            self.assertEqual(private_error,error)
            self.assertNotIn("旧安排",private_error)
            self.assertNotIn(initial["id"],private_error)
            wrong_version=dict(foreign_wrong,replaces=dict(reference(initial),version=2))
            self.assertEqual(await self.call(foreign,"remember",wrong_version,error=True),missing_error)
            owner_stale=await self.call(session,"remember",wrong_version,error=True)
            self.assertIn("has changed",owner_stale)
            owner_wrong_fact=await self.call(session,"remember",dict(foreign_wrong,fact_key="profile.target"),error=True)
            self.assertIn("same personal fact and topic",owner_wrong_fact)
            self.assertNotIn("remember",{tool.name for tool in (await view.list_tools()).tools})
            await self.call(view,"remember",dict(today,**options),error=True)
            self.assertEqual(before,self.snapshot())

            # Seed a successful pre-policy stdio-style write via the unchanged store contract.
            writer=self.lib.authorize(self.writer["config"]["env"]["MEMORY_TOKEN"])
            class FixtureDate(date):
                @classmethod
                def today(cls):
                    return D
            legacy=dict(today,kind="experience",replaces=reference(initial))
            with patch.object(store,"date",FixtureDate):
                _,saved=self.lib.create(legacy,writer)
            self.set_day(AFTER)
            same=await self.call(session,"remember",legacy)
            self.assertEqual(same["id"],saved["id"])
            self.assertFalse(same["created"])
            error=await self.call(session,"remember",dict(legacy,text="其他原话"),error=True)
            self.assertIn("source ID already used",error)
            self.assertEqual(await self.rows(session),[])
