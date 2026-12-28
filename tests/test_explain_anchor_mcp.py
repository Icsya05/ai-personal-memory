"""Regression tests through the desktop MCP stdio entry point."""
from contextlib import asynccontextmanager
from datetime import date, timedelta
from importlib.util import find_spec
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from personal_memory.workspace import Library, OWNER


ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless(find_spec("mcp"),"optional MCP client is unavailable")
class ExplainAnchorMCP(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.lib=Library(Path(directory.name)/"synthetic.db")
        self.grant=self.lib.grant(dict(name="合成练习只读",role="reader",scope="selected"))
        self.sequence=0

    def save(self, text, kind, label=None, *, topic="算法", age=0, visible=True, **extra):
        self.sequence+=1
        payload=dict(source_id=str(self.sequence),subject="self",kind=kind,topic=topic,text=text,
                     readers=[self.grant["id"]] if visible else [],
                     occurred_on=(date.today()-timedelta(days=age)).isoformat(),**extra)
        if label:
            payload["fact_key"]=label
        return self.lib.create(payload,OWNER)[1]["id"]

    @asynccontextmanager
    async def client(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params=StdioServerParameters(command=sys.executable,cwd=ROOT,
            env={"MEMORY_TOKEN":self.grant["config"]["env"]["MEMORY_TOKEN"]},
            args=["-X","utf8",str(ROOT/"memory_mcp.py"),str(self.lib.path)])
        async with stdio_client(params) as (receive,send), ClientSession(receive,send) as session:
            await session.initialize()
            yield session

    async def recall(self,session,query="背包状态",**extra):
        response=await session.call_tool("recall",dict(query=query,task="explain",**extra))
        self.assertFalse(response.isError,response.content)
        return json.loads(response.content[0].text)["evidence"]

    async def test_direct_exercise_and_matching_skill_with_and_without_topic(self):
        other=self.save("独立快速排序","skill","skill.sort")
        base=self.save("能写递推，初始化需提示","skill","skill.dp",age=5)
        a=self.save("【提示后完成】限时口述，背包状态没想出转移","exercise","skill.dp",age=2)
        global_stage=self.save("高三","background","profile.global.stage",topic="本人")
        method="在图书室按书架逐层登记和对照总数"
        bridge=self.save("图书室盘点","experience",topic="图书室",method=method)
        names={a:"A",base:"B",other:"C",global_stage:"global",bridge:"method"}
        async with self.client() as session:
            for scope in ({},{"topic":"算法"}):
                for limit in (1,2,6):
                    with self.subTest(scope=scope,limit=limit):
                        rows=await self.recall(session,limit=limit,**scope)
                        actual=[names[r["id"]] for r in rows]
                        expected=["A"] if limit==1 else ["A","B"]
                        if limit==6 and not scope:
                            expected.append("global")
                        self.assertEqual(actual,expected)
                        self.assertEqual(rows[0]["stage"],"提示后完成")
                        self.assertIn("限时口述",rows[0]["text"])
                        self.assertEqual(rows[0]["practice"]["independent_days"],0)
                        self.assertTrue(rows[0]["practice"]["needs_review"])
            for limit in (1,2,6):
                rows=await self.recall(session,method=method,limit=limit)
                ids=[r["id"] for r in rows]
                self.assertEqual(ids[:min(limit,2)],[a,base][:limit])
                self.assertEqual(len(ids),len(set(ids)))
                self.assertLessEqual(len(ids),limit)
                self.assertNotIn(other,ids)
                if limit==6:
                    self.assertIn(bridge,ids)
            self.assertEqual((await self.recall(session,"快速排序",limit=1))[0]["id"],other)
            # Two incidental matches on the exercise must not eclipse a more direct skill.
            self.assertEqual((await self.recall(session,"快速排序状态转移",limit=1))[0]["id"],other)
            self.assertEqual((await self.recall(session,"算法",limit=1))[0]["id"],other)
            self.assertEqual((await self.recall(session,"提示后完成",limit=1))[0]["id"],other)
            self.assertEqual(await self.recall(session,"山里看萤火虫"),[])
            self.save("较新的归并排序","skill","skill.merge")
            self.assertEqual([r["id"] for r in await self.recall(session,limit=2)],[a,base])

    async def test_help_phrases_do_not_select_an_unrelated_exercise(self):
        self.save("【提示后完成】背包状态不知道怎么做才对","exercise","skill.dp")
        self.save("初始化需提示","skill","skill.dp",age=2)
        sort=self.save("独立快速排序","skill","skill.sort")
        self.save("【仍有疑问】受力图该怎么画才对","exercise","skill.force",topic="物理")
        angle=self.save("会求斜面倾角","skill","skill.angle",topic="物理")
        async with self.client() as session:
            for query,topic,expected in (
                ("快速排序怎么做才对？","算法",sort),
                ("请问斜面倾角该怎么画才对？","物理",angle),
            ):
                for scope in ({},{"topic":topic}):
                    for limit in (1,2,6):
                        with self.subTest(query=query,scope=scope,limit=limit):
                            rows=await self.recall(session,query,limit=limit,**scope)
                            self.assertEqual(rows[0]["id"],expected)
            pure=await self.recall(session,"请问怎么做才对？",limit=1,topic="算法")
            self.assertEqual(pure[0]["id"],sort)

    async def test_clause_boundaries_and_particles_do_not_eclipse_content(self):
        fixtures=(
            ("算法","快速排序","背包状态不知道怎么做才对","快速排序怎么做才对呢？"),
            ("化学","离子方程式","配平氧化还原式该怎么写才对","离子方程式该怎么写才对啊？"),
            ("求职","求职简历","团队演示应该怎么写比较好","求职简历应该怎么写比较好呢？"),
            ("音乐","和弦转换","吉他指法怎么做才对，能讲一下吗","和弦转换怎么做才对，能讲一下吗？"),
        )
        cases=[]
        for topic,skill,unrelated,query in fixtures:
            self.save("【提示后完成】"+unrelated,"exercise","skill.unrelated",topic=topic)
            self.save("旧练习能复述开头","skill","skill.unrelated",topic=topic,age=2)
            expected=self.save("曾独立说明"+skill,"skill","skill.direct",topic=topic)
            cases.append((query,topic,expected))
        a=self.save("【提示后完成】盲读海图时选错等深线","exercise","skill.chart",topic="航海")
        self.save("能独立潮汐计算","skill","skill.tide",topic="航海")
        async with self.client() as session:
            for query,topic,expected in cases:
                for scope in ({},{"topic":topic}):
                    for limit in (1,2,6):
                        with self.subTest(query=query,scope=scope,limit=limit):
                            self.assertEqual((await self.recall(session,query,limit=limit,**scope))[0]["id"],expected)
            rows=await self.recall(session,"怎么做才对，盲读海图怎么读呢？",topic="航海",limit=1)
            self.assertEqual([r["id"] for r in rows],[a])

    def test_hybrid_vector_only_exercise_is_not_a_text_anchor(self):
        from personal_memory.retrieval import search
        common=dict(subject="self",topic="算法",topic_id="fiction",occurred_on=date.today().isoformat())
        a=dict(common,id="a",kind="exercise",fact_key="skill.dp",text="【提示后完成】背包状态")
        c=dict(common,id="c",kind="skill",fact_key="skill.sort",text="能独立快速排序")
        for text in (a["text"],a["text"]+"不知道怎么做才对"):
            with self.subTest(text=text):
                result=search([dict(a,text=text),c],
                    dict(task="explain",strategy="hybrid",query="快速排序怎么做才对？",limit=1),
                    vector_scores={"a":0.99,"c":0.0},prefer_practice=True)
                self.assertEqual([row["id"] for row in result],["c"])

    async def test_unavailable_or_other_topic_evidence_does_not_supply_coverage(self):
        a=self.save("【提示后完成】背包状态没想出转移","exercise","skill.dp",age=1)
        self.save("最新独立排序","skill","skill.sort")
        self.save("隐藏的同键基础","skill","skill.dp",visible=False)
        self.save("过期的同键基础","skill","skill.dp",age=3,
                  valid_until=(date.today()-timedelta(days=2)).isoformat())
        deleted=self.save("已删除的同键基础","skill","skill.dp")
        self.lib.edit(deleted,{"version":1},OWNER,delete=True)
        self.save("另一主题的同键基础","skill","skill.dp",topic="编程训练")
        self.save("【独立完成】另一主题练习","exercise","skill.dp",topic="编程训练")
        self.save("【独立完成】背包状态","exercise","skill.dp",visible=False)
        self.save("用户无权看的全局背景","background","profile.global.stage",topic="本人",visible=False)
        async with self.client() as session:
            for scope in ({},{"topic":"算法"}):
                with self.subTest(scope=scope):
                    rows=await self.recall(session,limit=6,**scope)
                    self.assertEqual([r["id"] for r in rows],[a])
                    self.assertEqual(rows[0]["practice"]["attempts"],1)
                    self.assertEqual(rows[0]["practice"]["independent_days"],0)

    async def test_untagged_exercise_keeps_previous_category_order(self):
        self.save("【提示后完成】背包状态没想出转移","exercise")
        skill=self.save("独立快速排序","skill","skill.sort")
        async with self.client() as session:
            rows=await self.recall(session,limit=1)
            self.assertEqual([r["id"] for r in rows],[skill])
