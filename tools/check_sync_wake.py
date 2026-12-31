"""Foreground wake checks with the shared panel and a synthetic RPC service."""
import base64
import os
from contextlib import nullcontext
from unittest.mock import patch
import threading
import tempfile
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from personal_memory.workspace import Library, serve

REF = "a" * 20
PROJECT = REF + ":sb_publishable_" + "p" * 20
REMOTE = "https://" + REF + ".supabase.co/"
PHONE = "https://synthetic-handset.invalid/"
HEADERS = {"Access-Control-Allow-Origin": "*",
           "Access-Control-Allow-Headers": "authorization,apikey,content-type"}


def run(browser, directory, phone):
    context = browser.new_context(service_workers="block")
    context.set_default_timeout(4500)
    db = directory / "synthetic.db"
    state = dict(key=base64.b64encode(bytes(32)).decode(), project=PROJECT,
                 binding=REF+"/fixture", generation="fixture", access="fixture",
                 expires=int(time.time()*1000)+3600000, rev=0, base={}, taskEnabled=True)
    server = None
    if not phone:
        library = Library(db)
        library.dispatch("POST", "/cloud/session", state)
        server = serve(db)
        threading.Thread(target=server.serve_forever, daemon=True).start()

    calls, held = [], []
    remote = {"shiyi": dict(rev=0), "shiyi_task": dict(rev=0)}
    block_next, fail_next = True, False
    task_state = {"rows": [], "stamp": 1, "rev": 0, "base": {}}
    errors = []

    def handset(op, data):
        if op == "cloudSession":
            if data is None:
                return state
            assert state.get("generation") == data.get("previous")
            state.clear()
            state.update(data)
            return {"ok": True}
        if op == "cloudStamp" or op == "cloudTaskstamp":
            return {"stamp": 1}
        if op == "cloudRead":
            return {"records": [], "stamp": 1}
        if op == "cloudTasks":
            return task_state
        if op == "cloudCommit" or op == "cloudTaskcommit":
            assert data.get("generation") == state["generation"]
            return {"ok": True, "stamp": 1}
        raise AssertionError("Unexpected synthetic WebView bridge operation")

    if phone:
        context.expose_function("syntheticHandset", handset)
        context.add_init_script("""window.Handset={};
            window.run=(op,data)=>syntheticHandset(op,data??null);
            window.reloadRows=async()=>{}; window.refreshTasks=async()=>{};""")
    context.add_init_script("""(() => {
        const install=window.setInterval;
        window.setInterval=(fn, delay, ...args)=>{
            if(delay===30000) window.runSyncTick=fn;
            return install(fn,delay,...args);
        };
    })()""")

    def route_handler(route):
        nonlocal block_next, fail_next
        url = route.request.url
        if url == PHONE:
            return route.fulfill(content_type="text/html; charset=utf-8",
                                 body='<button id="cloudOpen">账号与同步</button><script src="/cloud.js"></script>')
        if url == PHONE+"cloud.js":
            return route.fulfill(path=ROOT/"personal_memory/web/cloud.js")
        host = urlsplit(server.link).netloc if server else None
        if host and urlsplit(url).netloc == host:
            return route.continue_()
        if not url.startswith(REMOTE):
            return route.abort()
        if route.request.method == "OPTIONS":
            return route.fulfill(status=204,headers=HEADERS)
        name = url.rsplit("/",1)[1]
        calls.append(name)
        assert name in ("shiyi_read","shiyi_put","shiyi_task_read","shiyi_task_put")
        if name=="shiyi_read" and fail_next:
            fail_next=False
            return route.abort()
        if name=="shiyi_read" and block_next:
            block_next=False
            held.append(route)
            return
        channel,operation=name.rsplit("_",1)
        current=remote[channel]
        body=route.request.post_data_json
        if operation=="read":
            result=current if body["known"]!=current["rev"] else {"rev":current["rev"]}
        else:
            assert body["expected"]==current["rev"] and "payload" in body
            current.update(rev=current["rev"]+1,payload=body["payload"])
            result={"ok":True,"rev":current["rev"]}
        route.fulfill(json=result,headers=HEADERS)

    context.route("**/*", route_handler)
    page = context.new_page()
    page.on("pageerror",lambda exc: errors.append(str(exc)))
    try:
        page.goto(PHONE if phone else server.link)
        for _ in range(80):
            if held:
                break
            page.wait_for_timeout(30)
        assert held, "opening a signed-in app must start sync"
        page.evaluate("dispatchEvent(new Event('online')); dispatchEvent(new Event('online'))")
        held.pop().fulfill(json={"rev":0},headers=HEADERS)
        def wait_repeat(channel, count, reason):
            for _ in range(90):
                if calls.count(channel) >= count:
                    return
                page.wait_for_timeout(30)
            raise AssertionError(reason)
        wait_repeat("shiyi_read",2,"network wake during an in-flight startup sync was dropped")
        wait_repeat("shiyi_task_read",2,"a queued run must include previously enabled tasks")

        def wake(event, offline=False):
            expect(page.locator("#syncNow")).to_be_enabled()
            want=calls.count("shiyi_read")+1
            page.evaluate("(name)=>dispatchEvent(new Event(name))",event)
            wait_repeat("shiyi_read",want,"wake missing: "+event)
            if not offline:
                expect(page.locator("#syncStatus")).to_contain_text("已同步")
        resume = "shiyi-resume" if phone else "focus"
        wake(resume)
        before=len(calls)
        page.evaluate("(name)=>{Object.defineProperty(document,'hidden',{configurable:true,value:true});dispatchEvent(new Event(name))}",resume)
        page.wait_for_timeout(300)
        assert len(calls)==before, "hidden page sent a sync request"
        want=calls.count("shiyi_read")+1
        page.evaluate("dispatchEvent(new Event('shiyi-background-pulse'))")
        if phone:
            page.wait_for_timeout(300)
            assert len(calls)==before, "Android hidden page must ignore desktop heartbeat"
        else:
            wait_repeat("shiyi_read",want,"desktop tray heartbeat did not sync")
        expect(page.locator("#syncNow")).to_be_enabled()
        want=calls.count("shiyi_read")+1
        page.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")
        wait_repeat("shiyi_read",want,"return to a visible page did not sync")
        wake("shiyi-write")
        fail_next=True
        wake("online",offline=True)
        expect(page.locator("#syncStatus")).to_contain_text("联网后将自动重试")
        wake("online")

        # Invoke the existing timer callback after an artificial foreground interval.
        want=calls.count("shiyi_read")+1
        page.evaluate("""() => {
            const real=Date.now;
            Date.now=()=>real()+31000;
            runSyncTick();
            Date.now=real;
        }""")
        wait_repeat("shiyi_read",want,"foreground periodic check did not run")
        assert not errors
    finally:
        context.close()
        if server:
            server.shutdown()
            server.server_close()
    print("PASS", "shared Android panel + synthetic native bridge" if phone else "Windows owner page + synthetic SQLite")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="shiyi-auto-") as tmp, sync_playwright() as pw:
        binary=os.getenv("SHIYI_TEST_CHROMIUM")
        browser=pw.chromium.launch(executable_path=binary,headless=True,args=["--no-sandbox","--disable-dev-shm-usage","--disable-gpu"]) if binary else pw.chromium.launch(channel="msedge",headless=True)
        try:
            # The cloud harness uses only ephemeral synthetic credentials. Do not
            # replace DPAPI in application code or in actual Windows acceptance.
            fixture=patch("personal_memory.backup.protect",side_effect=lambda data,decrypt=False:data) if sys.platform!="win32" and binary else nullcontext()
            with fixture:
                run(browser,Path(tmp),False)
                run(browser,Path(tmp),True)
        finally:
            browser.close()
