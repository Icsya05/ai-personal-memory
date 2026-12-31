"""Real Windows owner DB + Java ReferenceStore through shared browser UI.
All cloud RPCs and accounts are synthetic; never access the real user library."""
import base64,json,os,subprocess,sys,tempfile,threading,time
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import expect,sync_playwright
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from personal_memory.workspace import Library,serve
REF="a"*20;PROJECT=REF+":sb_publishable_"+"p"*20;REMOTE="https://"+REF+".supabase.co/"
HEADERS={"Access-Control-Allow-Origin":"*","Access-Control-Allow-Headers":"authorization,apikey,content-type"}
def session():
    return dict(project=PROJECT,key=base64.b64encode(bytes(32)).decode(),binding=REF+"/fixture",
                access="synthetic",refresh="synthetic",expires=int(time.time()*1000)+3600000,
                generation="fixture",rev=0,base={},referenceEnabled=True,taskEnabled=False)

with tempfile.TemporaryDirectory(prefix="shiyi-ref-") as folder,sync_playwright() as pw:
    directory=Path(folder);classes=directory/"classes";classes.mkdir()
    jar=Path(sys.argv[2]);src=ROOT/"android/src/app/shiyi/memory"
    subprocess.run(["javac","-encoding","UTF-8","-cp",str(jar),"-d",str(classes),str(ROOT/"android/ReferenceSyncProbe.java"),
                    *(str(src/name) for name in ("Engine.java","Archive.java","TaskStore.java","ReferenceStore.java"))],check=True)
    java=subprocess.Popen(["java","-cp",str(classes)+os.pathsep+str(jar),"app.shiyi.memory.ReferenceSyncProbe",str(directory/"reference.json")],
                        stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding="utf-8")
    phone_session=session()
    def handset(op,body):
        if op=="cloudSession":
            if body.get("binding"):
                assert body["previous"]==phone_session["generation"]
                phone_session.clear();phone_session.update(body);return {"ok":True}
            return phone_session
        if op.startswith("reference") or op.startswith("cloudReference"):
            java.stdin.write(json.dumps(dict(op=op,args=body),ensure_ascii=False)+"\n");java.stdin.flush()
            result=json.loads(java.stdout.readline())
            if "error" in result:raise RuntimeError(result["error"])
            return result
        if op=="cloudRead":return dict(stamp=1,records=[])
        if op=="cloudStamp":return dict(stamp=1)
        if op=="cloudCommit":return dict(ok=True,stamp=1)
        if op=="list":return {"memories":[]}
        if op=="updateInfo":return {"enabled":False,"current":"fixture"}
        return {}
    remote={"shiyi":dict(rev=0),"shiyi_reference":dict(rev=0)}
    def rpc(route):
        req=route.request
        if req.method=="OPTIONS":return route.fulfill(status=204,headers=HEADERS)
        body=req.post_data_json
        name=req.url.split("/")[-1]
        prefix,action=name.rsplit("_",1)
        if prefix not in remote:raise AssertionError(name)
        item=remote[prefix]
        if action=="read":
            result=dict(rev=item["rev"])
            if body["known"]!=item["rev"] and item.get("payload"):result["payload"]=item["payload"]
        elif action=="put":
            good=body["expected"]==item["rev"]
            if good:item.update(rev=item["rev"]+1,payload=body["payload"])
            result=dict(ok=good,rev=item["rev"] if good else None)
        else:raise AssertionError(name)
        route.fulfill(json=result,headers=HEADERS)
    lib=Library(directory/"test.db")
    ident=lib.dispatch("POST","/memories",dict(topic="Synthetic original",text="Summary",kind="knowledge",subject="reference",occurred_on="2025-01-01"))["id"]
    with lib.connection(write=True) as db:db.execute("INSERT INTO notion_documents VALUES(?,?,?,?)",(ident,"notes","{}","Original reference body with https://fixture.invalid/a"))
    lib.dispatch("POST","/cloud/session",session())
    server=serve(lib.path);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    browser=pw.chromium.launch(executable_path=sys.argv[1],headless=True,args=["--no-sandbox"])
    try:
        pc=browser.new_page();origin=urlsplit(server.link).netloc
        pc.route("**/*",lambda r:rpc(r) if r.request.url.startswith(REMOTE) else r.continue_() if urlsplit(r.request.url).netloc==origin else r.abort())
        pc.goto(server.link)
        pc.click("#cloudOpen");pc.locator("#syncNow:enabled").click()
        expect(pc.locator("#syncReferenceInfo")).to_contain_text("参考资料已同步",timeout=15000)
        pc.click("#syncClose")
        pc.click("#referenceOpen");expect(pc.locator(".referenceRows")).to_contain_text("Synthetic original")
        pc.locator(".referenceRow").click();expect(pc.locator('[name="body"]')).to_have_value("Original reference body with https://fixture.invalid/a")
        pc.locator(".referenceHeading button").click()
        phone=browser.new_page(viewport={"width":390,"height":820})
        phone.expose_function("referenceHandset",handset)
        phone.add_init_script("""window.Handset={send:(id,op,body)=>referenceHandset(op,JSON.parse(body)).then(x=>receive(id,JSON.stringify(x),false),e=>receive(id,String(e),true)),copy:()=>{}}""")
        base="https://fixture.invalid/"
        def route(r):
            url=r.request.url
            if url.startswith(REMOTE):return rpc(r)
            if not url.startswith(base):return r.abort()
            name=url[len(base):] or "index.html"
            if "/" in name:return r.abort()
            file=next((p for p in [ROOT/"android/assets"/name,ROOT/"personal_memory/web"/name,ROOT/"docs/guide"/name] if p.is_file()),None)
            return r.fulfill(path=str(file)) if file else r.abort()
        phone.route("**/*",route);phone.goto(base)
        phone.locator('nav button[data-tab="settings"]').click();phone.click("#cloudOpen")
        phone.locator("#syncNow:enabled").click();expect(phone.locator("#syncReferenceInfo")).to_contain_text("参考资料已同步",timeout=15000)
        phone.click("#syncClose");phone.click("#referenceOpen");expect(phone.locator(".referenceRows")).to_contain_text("Synthetic original")
        phone.locator(".referenceRow").click();phone.locator('[name="body"]').fill("Edited on native phone fixture 🧠 https://fixture.invalid/b")
        phone.locator(".referenceForm button[type=submit]").click();expect(phone.locator(".referenceRows")).to_contain_text("Synthetic original")
        phone.locator(".referenceHeading button").click();phone.click("#cloudOpen")
        phone.locator("#syncNow:enabled").click();expect(phone.locator("#syncReferenceInfo")).to_contain_text("版本 2",timeout=15000)
        pc.click("#cloudOpen");pc.locator("#syncNow:enabled").click();expect(pc.locator("#syncReferenceInfo")).to_contain_text("版本 2",timeout=15000)
        pc.click("#syncClose");pc.click("#referenceOpen");pc.locator(".referenceRow").click()
        expect(pc.locator('[name="body"]')).to_have_value("Edited on native phone fixture 🧠 https://fixture.invalid/b")
        with lib.connection() as db:assert db.execute("SELECT body FROM notion_documents WHERE memory_id=?",(ident,)).fetchone()[0].startswith("Original reference")
        assert remote["shiyi_reference"]["rev"]==2
        print("PASS real SQLite + native Java reference archive, encrypted sync both directions, same ID, exact Unicode/body, legacy source preserved")
    finally:
        browser.close();server.shutdown();server.server_close();thread.join()
        java.stdin.close();java.wait(timeout=10)
