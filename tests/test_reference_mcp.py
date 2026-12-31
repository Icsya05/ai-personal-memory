import asyncio,sys,tempfile,unittest
from pathlib import Path
from personal_memory.workspace import Library

class NativeReferenceMCP(unittest.TestCase):
    def test_independent_reference_scope_and_real_stdio(self):
        from mcp import ClientSession,StdioServerParameters
        from mcp.client.stdio import stdio_client
        import json
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/"test.db";lib=Library(db)
            def grant(name,role,access=False):
                return lib.grant(dict(name=name,role=role,scope="all_self",reference_access=access))
            a=grant("Writer","writer",True);b=grant("Reader","reader",True);c=grant("Ordinary","writer")
            root=Path(__file__).resolve().parents[1]
            plan=dict(request_id="20000000-0000-4000-8000-000000000001",topic="Synthetic reference",text="Summary",body="Source body 🧠 "+("Long text. "*800),occurred_on="2025-01-01")
            async def run(grant,fn):
                server=StdioServerParameters(command=sys.executable,cwd=root,env={"MEMORY_TOKEN":grant["config"]["env"]["MEMORY_TOKEN"]},args=["-X","utf8",str(root/"memory_mcp.py"),str(db)])
                async with stdio_client(server) as (r,w):
                    async with ClientSession(r,w) as session:
                        await session.initialize()
                        async def call(name,error=False,**args):
                            result=await session.call_tool(name,args)
                            self.assertEqual(result.isError,error,str(result.content))
                            if not error:return json.loads(result.content[0].text)
                        await fn(call,session)
            async def exercise():
                async def no(call,session):await call("reference_search",error=True,query="")
                await run(c,no)
                async def writer(call,session):
                    self.assertIn("reference_create",{t.name for t in (await session.list_tools()).tools})
                    made=await call("reference_create",**plan);self.assertTrue(made["created"])
                    self.assertFalse((await call("reference_create",**plan))["created"])
                    await call("reference_create",error=True,**dict(plan,body="Conflict"))
                    doc=made["document_id"];found=(await call("reference_search",query="Synthetic"))["results"][0]
                    self.assertEqual(found["subject"],"reference")
                    offset=0;parts=[]
                    while offset is not None:
                        piece=await call("reference_read",document_id=doc,offset=offset,expected_version=found["version"])
                        parts.append(piece["text"]);offset=piece["next_offset"]
                    self.assertEqual("".join(parts),plan["body"])
                    updated=await call("reference_update",document_id=doc,expected_version=found["version"],body="Corrected")
                    await call("reference_update",error=True,document_id=doc,expected_version=found["version"],body="Stale")
                    async def reader(read,rs):
                        self.assertNotIn("reference_create",{t.name for t in (await rs.list_tools()).tools})
                        self.assertEqual((await read("reference_read",document_id=doc))["text"],"Corrected")
                        await read("reference_create",error=True,**plan)
                    await run(b,reader)
                    lib.dispatch("POST","/connections/"+a["id"]+"/references",{"enabled":False})
                    await call("reference_search",error=True,query="")
                await run(a,writer)
            asyncio.run(exercise())
            self.assertEqual(lib.dispatch("GET","/cloud/read",{})["records"],[])
