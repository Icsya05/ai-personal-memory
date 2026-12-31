from pathlib import Path
import tempfile, threading, time
from playwright.sync_api import sync_playwright
from personal_memory.workspace import serve
ROOT=Path(__file__).resolve().parent.parent
RULE=(ROOT/"docs/guide/shiyi-memory-rules.txt").read_text(encoding="utf-8").strip()
EDGE=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

def wait_value(page, predicate):
    for _ in range(80):
        value=page.locator('#memoryRules textarea').input_value()
        if predicate(value):return value
        time.sleep(.06)
    raise AssertionError('Rule text not updated')

def verify(page, copied):
    page.locator("#memoryRuleMode").wait_for()
    page.locator("#memoryRulePreview").click()
    wait_value(page,lambda v:len(v)>400)
    assert page.locator("#memoryRules textarea").input_value()==RULE
    page.locator("#memoryRuleConfirm").check()
    wait_value(page,lambda v:len(v)>len(RULE))
    assert page.locator("#memoryRules textarea").input_value().startswith(RULE)
    page.locator("#memoryRuleMode").select_option("manual")
    wait_value(page,lambda v:RULE.splitlines()[1] not in v and len(v)>250)
    manual=page.locator("#memoryRules textarea").input_value()
    assert not manual.startswith(RULE.splitlines()[0])
    page.locator("#memoryRuleCopy").click()
    page.locator("#memoryRuleCopy:enabled").wait_for()
    actual=copied()
    assert (actual or '').replace('\r\n','\n')==manual, (len(actual or ''),len(manual))
    page.locator("#memoryRuleMode").select_option("pause")
    assert page.locator("#memoryRuleConfirm").is_disabled()
    wait_value(page,lambda v:0<len(v)<100)
    page.locator("#memoryRuleMode").select_option("auto")
    page.locator("#memoryRuleConfirm").uncheck()
    wait_value(page,lambda v:v==RULE)
    assert page.locator("#memoryRules textarea").input_value()==RULE

with tempfile.TemporaryDirectory() as temp:
    server=serve(Path(temp)/"fixture.sqlite3")
    t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
    try:
      with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=EDGE,headless=True,args=["--no-sandbox"])
        ctx=browser.new_context(permissions=["clipboard-read","clipboard-write"],viewport={"width":1152,"height":810})
        page=ctx.new_page()
        page.goto(server.link)
        page.locator("#connect").click()
        verify(page,lambda:page.evaluate("() => navigator.clipboard.readText()"))
        print("PASS Windows actual empty workspace, canonical rule, modes, copy")
        ctx.close()
        ctx=browser.new_context(viewport={"width":390,"height":844})
        page=ctx.new_page()
        page.add_init_script("""window.Handset={send(id,action,body){setTimeout(()=>window.receive(id,JSON.stringify(action==='list'?{memories:[]}:{}),false),0)},copy(text){window.copied=text}};""")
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
        page.route("**/*",route);page.goto(origin)
        page.locator("[data-tab=settings]").click()
        verify(page,lambda:page.evaluate("() => window.copied"))
        print("PASS Android actual layout with empty simulated handset, canonical rule, modes, copy")
        browser.close()
    finally:
      server.shutdown();server.server_close()
