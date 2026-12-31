
"""Real shared reference-list layout: every reference preview fits inside its hit target."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from playwright.sync_api import sync_playwright
from personal_memory.workspace import Library,serve

ROOT=Path(__file__).resolve().parent.parent
EDGE=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
def check(page):
    page.locator('#referenceOpen').click()
    page.locator('.referenceRow').first.wait_for()
    result=page.locator('.referenceRow').evaluate_all("""rows => rows.map((row, i) => {
      const r=row.getBoundingClientRect();
      const bounds=Array.from(row.children, n=>({tag:n.tagName, ...n.getBoundingClientRect().toJSON()}));
      return {i, width:r.width, height:r.height, rowsOverlap:i>0 && r.top < rows[i-1].getBoundingClientRect().bottom,
      childrenClipped:bounds.filter(n=>n.top<r.top-1||n.bottom>r.bottom+1||n.left<r.left-1||n.right>r.right+1)};
    })""")
    assert len(result)==3, result
    assert all(not x['rowsOverlap'] and not x['childrenClipped'] for x in result), result
    assert page.locator('.referenceRow p').first.is_visible()
    page.locator('.referenceRow').first.click()
    page.locator('textarea[name=body]').wait_for()

with TemporaryDirectory(prefix="shiyi-ref-ui-fixture-") as tmp:
    db=Path(tmp)/"fixture.sqlite3";lib=Library(db)
    for n in range(3):
        state=lib.dispatch("GET","/references/archive",{})
        r=lib.dispatch("POST","/references/save",{"stamp":state["stamp"],"topic":"合成参考资料 "+str(n)+" 中文长标题"*8,"section":"示例来源","kind":"knowledge","text":"示例摘要：保留依据和来源。"*10,"body":"真实界面合成正文。","occurred_on":"2026-12-29"});assert r["ok"]
    state=lib.dispatch("GET","/references/archive",{})
    server=serve(db);threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=EDGE,headless=True,args=["--no-sandbox"])
            desktop=browser.new_page(viewport={"width":1440,"height":1000})
            desktop.goto(server.link);check(desktop);desktop.close()
            print("PASS Windows reference title, source and preview stay within their click targets")
            phone=browser.new_page(viewport={"width":390,"height":844})
            phone.add_init_script("const fixture="+json.dumps(state,ensure_ascii=False)+";window.Handset={send(id,action,body){setTimeout(()=>window.receive(id,JSON.stringify(action==='referenceArchive'?fixture:action==='list'?{memories:[]}:{}),false),0)},copy(){}};")
            origin="https://app.shiyi.invalid/"
            def route(r):
                url=r.request.url
                if not url.startswith(origin):return r.abort()
                name=url[len(origin):].split("?")[0] or "index.html"
                p=(ROOT/"android/assets"/name)
                if name=="shiyi-memory-rules.txt":p=ROOT/"docs/guide"/name
                elif not p.is_file():p=ROOT/"personal_memory/web"/name
                if not p.is_file():return r.abort()
                r.fulfill(path=str(p))
            phone.route("**/*",route);phone.goto(origin);check(phone)
            print("PASS actual Android shared reference layout at 390 CSS pixels")
            browser.close()
    finally:
        server.shutdown();server.server_close()
