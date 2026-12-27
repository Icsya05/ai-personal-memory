"""Exercise Windows handoff through a real MCP stdio client and a fresh synthetic library."""
import asyncio
from datetime import date, timedelta
from importlib.util import find_spec
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from personal_memory.workspace import Library


def compact(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"))


@unittest.skipUnless(find_spec("mcp"),"optional MCP client is unavailable")
class HandoffMCPTests(unittest.TestCase):
    def test_focused_attempt_releases_original_only_with_explicit_read(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with TemporaryDirectory() as temp:
            db=Path(temp)/"synthetic.db"
            lib=Library(db)
            grant=lib.grant(dict(name="合成家教",role="reader",scope="selected"))
            token=grant["config"]["env"]["MEMORY_TOKEN"]
            readers=[grant["id"]]
            today=date.today()
            yesterday=today-timedelta(days=1)
            title="极限接续题"
            knowledge="数列极限"
            body,approach,method="混合正文哨兵","旧做法哨兵","旧方法哨兵"

            def task(name,**extra):
                return lib.dispatch("POST","/projects",dict(title=name,goal="独立说明",
                                                            readers=readers,**extra))["id"]

            def entry(task_id,kind,**extra):
                return lib.dispatch("POST","/projects/entry",dict(task_id=task_id,kind=kind,
                                                                occurred_on=yesterday.isoformat(),**extra))

            ident=task("极限练习",label_rules="方法："+method+"、夹逼定理")
            other=task("另一项练习")
            target=entry(ident,"attempt",title=title,body=body,approach=approach,method=method,
                         gap="找不到上界",stage="提示后完成",knowledge=knowledge,ability="限时口试")
            alternate=entry(ident,"attempt",title="另一道题",body="另一条正文",stage="独立完成")
            archived=entry(ident,"attempt",title="已归档题目",body="归档正文哨兵",review="archive")
            book=entry(ident,"material",title="分析教材",body="目录\f夹逼定理可由上下界验证。",source="教材出处",
                       valid_until=today.isoformat())
            expired=entry(ident,"material",title="过期讲义",body="过期正文哨兵",valid_until=yesterday.isoformat())
            entry(ident,"progress",title="近期进展",body="刚完成定义练习",next_step="核对上下界")
            for text,allowed in (("数列极限已接触过等价定义",readers),("数列极限私有普通哨兵",[])):
                lib.dispatch("POST","/memories",dict(topic=knowledge,text=text,kind="skill",subject="self",
                                                    occurred_on=today.isoformat(),readers=allowed))

            lib.dispatch("POST","/memories",dict(topic=knowledge+"旧例",text=knowledge+"普通旧例哨兵",
                kind="exercise",subject="self",occurred_on=today.isoformat(),readers=readers))

            root=Path(__file__).resolve().parents[1]
            env={"MEMORY_TOKEN":token}
            binary=os.environ.get("SHIYI_TEST_MCP_BIN")
            server=StdioServerParameters(command=binary or sys.executable,cwd=root,env=env,
              args=[str(db)] if binary else ["-X","utf8",str(root/"memory_mcp.py"),str(db)])

            async def check():
                async with stdio_client(server) as (reader,writer):
                    async with ClientSession(reader,writer) as session:
                        await session.initialize()

                        async def call(tool,error=False,**data):
                            reply=await session.call_tool(tool,data)
                            self.assertEqual(bool(reply.isError),error,reply.content)
                            if not error:
                                return json.loads(reply.content[0].text)

                        ref=dict(task_id=ident,entry_id=target["id"],entry_version=target["version"],part="1.1")
                        first=await call("task_open",**ref)
                        query=dict(run_id=first["run_id"],query=knowledge,purpose="explain")
                        explained=await call("task_recall",**query)
                        for packet,limit in ((first,1500),(explained,1200)):
                            serialized=compact(packet)
                            self.assertLessEqual(len(serialized),limit)
                            self.assertNotIn("私有普通哨兵",serialized)
                            for sentinel in (body,approach,method):
                                self.assertNotIn(sentinel,serialized)
                        self.assertNotIn("普通旧例哨兵",compact(first))
                        self.assertEqual(first["focus"],dict(id=target["id"],version=1,kind="attempt",part="1.1"))
                        one,=first["attempts"]
                        self.assertEqual([one[k] for k in ("id","title","occurred_on","ability","stage","gap")],
                            [target["id"],title,yesterday.isoformat(),"限时口试","提示后完成","找不到上界"])
                        self.assertEqual(first["progress"]["next_step"],"核对上下界")
                        self.assertEqual(first["materials"][0]["matched_term"],"夹逼定理")
                        self.assertEqual(first["materials"][0]["id"],book["id"])
                        self.assertIn("数列极限已接触过等价定义",compact(first["supplement"]))

                        same=dict(run_id=first["run_id"],material_id=first["focus"]["id"],
                                  entry_version=first["focus"]["version"],part=first["focus"]["part"])
                        explicit=await call("task_read",**same)
                        self.assertEqual(explicit["id"],target["id"])
                        self.assertNotEqual(explicit["id"],alternate["id"])
                        self.assertEqual([explicit[k] for k in ("excerpt","approach","method")],[body,approach,method])
                        book_open=await call("task_open",task_id=ident,entry_id=book["id"],entry_version=1,part="2.1")
                        self.assertIn("夹逼定理",compact(book_open["materials"]))
                        old_call=await call("task_read",run_id=book_open["run_id"],material_id=book["id"],part="2.1")
                        self.assertEqual(old_call["excerpt"],"夹逼定理可由上下界验证。")
                        await call("task_open",error=True,**dict(ref,task_id=other))
                        run_other=(await call("task_open",task_id=other))["run_id"]
                        await call("task_read",error=True,**dict(same,run_id=run_other))
                        await call("task_open",error=True,task_id=ident,entry_id=expired["id"],entry_version=1)
                        await call("task_read",error=True,run_id=first["run_id"],material_id=expired["id"])
                        await call("task_read",error=True,**dict(same,material_id=archived["id"]))
                        saved=lib.dispatch("POST","/projects/read",dict(task_id=ident,id=target["id"]))
                        lib.dispatch("PATCH","/projects/entry",dict(saved,body="新版正文"))
                        await call("task_open",error=True,**ref)
                        await call("task_read",error=True,**same)
                        updated=await call("task_open",**dict(ref,entry_version=2))
                        current=dict(same,run_id=updated["run_id"],entry_version=2)
                        lib.dispatch("PATCH","/projects",dict(id=ident,title="极限练习",goal="独立说明",version=1,readers=[]))
                        await call("task_read",error=True,**current)
                        await call("task_open",error=True,**dict(ref,entry_version=2))
                        lib.dispatch("DELETE","/connections/"+grant["id"],{})
                        await call("task_recall",error=True,run_id=run_other,query=knowledge,purpose="explain")
                        evidence=os.environ.get("SHIYI_TEST_MCP_EVIDENCE")
                        if evidence:
                            Path(evidence).write_text(json.dumps(dict(open=first,explain=explained,read=explicit,
                                open_chars=len(compact(first)),explain_chars=len(compact(explained))),
                                ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

            asyncio.run(check())
