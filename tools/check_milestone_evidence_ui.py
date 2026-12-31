"""Actual isolated desktop and Android-layout progress view acceptance."""
import json,sys,tempfile,threading
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from personal_memory.workspace import Library,serve

def seed(lib):
    day=date.today().isoformat()
    ident=lib.dispatch("POST","/projects",dict(title="Synthetic pottery",goal="Practice",readers=[]))["id"]
    def add(title,body,state):
        return lib.dispatch("POST","/projects/entry",dict(task_id=ident,kind="milestone",title=title,body=body,occurred_on=day,milestone_state=state))["id"]
    legacy=add("Legacy","No evidence","planned")
    with lib.connection(write=True) as db:db.execute("UPDATE project_entries SET milestone_state='done' WHERE id=?",(legacy,))
    add("Verified","One sample\n\n【完成依据】\nActual completed sample","done")
    add("Working","Plan","active")
    return ident

def validate(page):
    progress=page.locator(".taskProgressEvidence").first
    expect(progress).to_contain_text("1/3")
    expect(progress).to_contain_text("33%")
    expect(progress).to_contain_text("待核实")
    assert progress.locator("progress").get_attribute("value")=="33"

with tempfile.TemporaryDirectory() as directory,sync_playwright() as pw:
    lib=Library(Path(directory)/"test.db");ident=seed(lib)
    server=serve(lib.path);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    browser=pw.chromium.launch(executable_path=sys.argv[1],headless=True,args=["--no-sandbox"])
    try:
        page=browser.new_page();origin=urlsplit(server.link).netloc
        page.route("**/*",lambda r:r.continue_() if urlsplit(r.request.url).netloc==origin else r.abort())
        page.goto(server.link);page.locator("#taskNav").click();validate(page)
        page.locator(".tCard").first.click();validate(page)
        page.close()
        from personal_memory.task_cloud import read
        with lib.connection() as db: state=read(db)
        phone=browser.new_page(viewport={"width":390,"height":820})
        phone.add_init_script("""state=>{
          window.Handset={send:(id,op,body)=>setTimeout(()=>{
            const result=op==='cloudTasks'?state:op==='list'?{memories:[]}:op==='cloudSession'?{}:op==='updateInfo'?{enabled:false,current:'fixture'}:{};
            receive(id,JSON.stringify(result),false)
          },0),copy:()=>{}}
        }""".replace("state=>","(state=>") + ")("+json.dumps(state,ensure_ascii=False)+")")
        base="https://fixture.invalid/"
        def route(r):
            url=r.request.url
            if not url.startswith(base):return r.abort()
            name=url[len(base):] or "index.html"
            if "/" in name:return r.abort()
            candidates=[ROOT/"android/assets"/name,ROOT/"personal_memory/web"/name,ROOT/"docs/guide"/name]
            file=next((p for p in candidates if p.is_file()),None)
            return r.fulfill(path=str(file)) if file else r.abort()
        phone.route("**/*",route);phone.goto(base)
        phone.locator('nav button[data-tab="tasks"]').click();validate(phone)
        phone.locator('#taskScreen .row').first.click();validate(phone)
        print("PASS real Windows owner page and Android layout: one confirmed of three; old done unverified")
    finally:
        browser.close();server.shutdown();server.server_close();thread.join()
