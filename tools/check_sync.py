"""Windows + Android UI, real SQLite and Java Engine, simulated Auth, Keystore and RPC transport."""
import json
import re
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from personal_memory.workspace import serve


def test(tmp, browser, engine):
    server = serve(tmp / "desktop.db")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    errors, vault, session = [], dict(rev=0), {}

    tasks=dict(rev=0)

    def handset(op, body):
        args = json.loads(body)
        if op == "cloudSession":
            if args:
                session.update(args)
                for k in set(session) - set(args):
                    del session[k]
                return '{"ok":true}'
            return json.dumps(session)
        engine.stdin.write(json.dumps(dict(op=op, args=args)) + "\n")
        engine.stdin.flush()
        return engine.stdout.readline()

    def handler(route):
        req = route.request
        body = req.post_data_json or {}
        assert "虚构" not in str(body)
        if "/auth/v1/logout" in req.url:
            data = {}
        elif "/auth/v1/" in req.url:
            data = dict(access_token="demo", refresh_token="refresh", expires_in=3600,
                        user=dict(id="demo", email="demo@example.org"))
        elif req.url.endswith("/shiyi_task_read"):
            data=tasks if body["known"]!=tasks["rev"] else dict(rev=tasks["rev"])
        elif req.url.endswith("/shiyi_task_put"):
            assert body["expected"]==tasks["rev"]
            tasks.update(payload=body["payload"],rev=tasks["rev"]+1)
            data=dict(ok=True,rev=tasks["rev"])
        elif req.url.endswith("/shiyi_read"):
            data = vault if body["known"] != vault["rev"] else dict(rev=vault["rev"])
        elif req.url.endswith("/shiyi_put"):
            assert body["expected"] == vault["rev"]
            vault.update(payload=body["payload"], rev=vault["rev"]+1)
            data = dict(ok=True, rev=vault["rev"])
        else:
            raise AssertionError(req.url)
        route.fulfill(json=data, headers={"Access-Control-Allow-Origin":"*",
                      "Access-Control-Allow-Headers":"authorization,apikey,content-type"})

    def asset(route):
        name = route.request.url.rsplit("/",1)[1]
        base = ROOT / ("personal_memory/web" if name.startswith("cloud.") else "android/assets")
        if name in ("index.html","mobile.js","tasks.js","mobile.css","cloud.js","cloud.css"):
            route.fulfill(path=base / name)
        else:
            route.abort()

    def login(page):
        page.click("#cloudOpen")
        if page.is_visible("#syncProject"):
            page.fill("#syncProject","a"*20+":sb_publishable_"+"z"*25)
        page.fill("#syncEmail","demo@example.org")
        page.fill("#syncPass","demo-password")
        page.fill("#syncSecret","local-only-passphrase")
        page.check("#syncConsent")
        page.click("#syncSignIn")
        expect(page.locator("#syncStatus")).to_contain_text("已同步")
        assert page.locator("#cloudPanel").evaluate("(p)=>p.scrollWidth<=p.clientWidth")
        page.click("#syncClose")

    def pull(page):
        page.click("#cloudOpen")
        page.click("#syncNow")
        expect(page.locator("#syncNow")).to_be_enabled()
        expect(page.locator("#syncStatus")).to_have_text(re.compile("^已同步"))
        page.click("#syncClose")

    try:
        pc = browser.new_page()
        mobile = browser.new_page(viewport=dict(width=360,height=760))
        for page in (pc,mobile):
            page.set_default_timeout(5000)
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.on("dialog",lambda d: d.accept())
            page.route("https://*.supabase.co/**",handler)
        mobile.route("https://app.shiyi.invalid/**",asset)
        mobile.expose_function("dispatchNative",handset)
        mobile.add_init_script("""let pieces='';
          window.Handset={send:(id,op,body)=>dispatchNative(op,body).then(s=>{
            for(let i=0;i<s.length;i+=12000)receivePart(id,s.slice(i,i+12000),i+12000>=s.length)
          }),sendPiece:(id,op,data,first,last)=>{
            if(first)pieces='';
            pieces+=data;
            if(last){window.largeTransfer=true;Handset.send(id,op,pieces)}
          }}""")
        pc.goto(server.link)
        mobile.goto("https://app.shiyi.invalid/index.html")
        pc.get_by_role("button",name="新建记忆",exact=True).first.click()
        pc.fill('[name="topic"]',"测试")
        pc.fill('[name="text"]',"虚构电脑记录")
        pc.click("#save")
        pc.get_by_text("虚构电脑记录",exact=True).first.wait_for()
        assert vault["rev"]==0
        login(pc)
        mobile.click('[data-tab="settings"]')
        login(mobile)
        mobile.click('[data-tab="local"]')
        mobile.locator("#rows").get_by_text("虚构电脑记录",exact=True).first.click()
        assert not mobile.is_checked("#share")
        mobile.fill("#text","虚构手机修改")
        mobile.click("#save")
        for _ in range(50):
            if vault["rev"] >= 2:
                break
            mobile.wait_for_timeout(100)
        assert vault["rev"] == 2
        pull(pc)
        backup=pc.evaluate("() => api('/backup/export','POST',{password:'only-fake-records'})")
        backup["password"]="only-fake-records"
        pc.locator("#rows").get_by_text("虚构手机修改",exact=True).first.click()
        pc.click("#remove")
        pc.locator("#editor").wait_for(state="hidden")
        pull(pc)
        mobile.click('[data-tab="settings"]')
        pull(mobile)
        assert json.loads(handset("cloudRead","{}"))["records"][0]["deleted"]
        pc.click("#cloudOpen")
        pc.click("#syncExit")
        pc.locator("#syncSignIn").wait_for()
        pc.click("#syncClose")
        login(pc)
        assert vault["rev"]==3 and not errors, errors
        def logout(page):
            page.click("#cloudOpen")
            page.click("#syncExit")
            page.locator("#syncSignIn").wait_for()
            page.click("#syncClose")

        def alive():
            return [r for r in json.loads(handset("cloudRead","{}"))["records"] if not r.get("deleted")]

        logout(pc)
        pc.evaluate("""async data => {
            const preview=await api('/backup/preview','POST',data);
            return api('/backup/restore','POST',{...data,confirm:preview.confirm})
        }""",backup)
        login(pc)
        pull(mobile)
        assert len(alive())==1 and alive()[0]["text"]=="虚构手机修改"
        old=alive()[0]["id"]
        handset("backup","{}")
        handset("delete",json.dumps(dict(id=old,version=1)))
        pull(mobile)
        pull(pc)
        assert not alive()
        logout(mobile)
        handset("restore","{}")
        login(mobile)
        pull(pc)
        pull(mobile)
        assert len(alive())==1 and alive()[0]["id"]!=old and not alive()[0].get("restoring")
        assert len(pc.evaluate("async ()=>(await api('/state')).memories"))==1
        assert vault["rev"]==6 and not errors,errors
        task=pc.evaluate("""() => api('/projects','POST',{title:'虚构数学竞赛',goal:'先检查适用条件',target_on:'2027-05-01'})""")
        pc.evaluate("""id=>api('/projects/entry','POST',{task_id:id,title:'参考讲义',kind:'material',
             body:'封面'+'附录🌱'.repeat(15000)+'\\f夹逼定理与估计误差',edition:'第三版',valid_until:'2099-05-01',source:'虚构教材',occurred_on:'2026-01-01'})""",task["id"])
        pc.evaluate("""async id=>{
            const add=record=>api('/projects/entry','POST',{task_id:id,occurred_on:'2026-01-01',...record})
            await add({title:'完成初赛真题',kind:'milestone',milestone_state:'active',due_on:'2027-01-01',body:'独立做一整套'})
            await add({title:'夹逼法练习',kind:'attempt',ability:'检查条件',knowledge:'极限',stage:'提示后完成',gap:'漏了正性',body:'看提示后检查'})
            await add({title:'变式练习',kind:'attempt',ability:'检查条件',knowledge:'极限',stage:'独立完成',body:'能自己检查',occurred_on:'2026-01-03'})
        }""",task["id"])
        pull(pc)
        assert tasks["rev"]==0
        for page in (pc,mobile):
            page.click("#cloudOpen")
            page.check("#syncTasks")
            expect(page.locator("#syncTaskInfo")).to_contain_text("长任务已同步")
            page.click("#syncClose")
        assert tasks["rev"]==1
        mobile.click('[data-tab="tasks"]')
        mobile.locator("#taskScreen .row").first.click()
        expect(mobile.locator(".taskSky")).to_contain_text("2027-05-01")
        assert mobile.evaluate("window.largeTransfer")
        expect(mobile.locator(".taskPoint")).to_contain_text("完成初赛真题")
        mobile.locator(".taskChanges summary").click()
        expect(mobile.locator(".taskChanges")).to_contain_text("独立完成 1 天")
        mobile.locator(".taskChanges summary").click()
        mobile.fill("#taskScreen input[type=search]","估计误差")
        mobile.locator(".taskItems .row").first.click()
        expect(mobile.locator("#taskDetail")).to_contain_text("第 2 / 2 页")
        mobile.locator("#taskDetail").get_by_text("交给 AI").click()
        expect(mobile.locator("#context")).not_to_have_value(re.compile("夹逼定理与估计误差|封面|虚构教材"))
        expect(mobile.locator("#includePage")).not_to_be_checked()
        mobile.check("#includePage")
        expect(mobile.locator("#context")).to_have_value(re.compile("第 2 页节选\\n出处：虚构教材\\n夹逼定理与估计误差"))
        assert "封面" not in mobile.input_value("#context")
        edited = mobile.input_value("#context") + "（本人编辑）"
        mobile.fill("#context", edited)
        mobile.locator("#includePage").click()
        expect(mobile.locator("#includePage")).to_be_checked()
        expect(mobile.locator("#context")).to_have_value(edited)
        mobile.click("#ai .close")
        expect(mobile.locator("#taskDetail")).to_contain_text("第三版")
        mobile.locator("#taskDetail").get_by_text("上一页", exact=True).click()
        mobile.locator("#taskDetail").get_by_text("交给 AI").click()
        expect(mobile.locator("#context")).not_to_have_value(re.compile("夹逼定理与估计误差|封面|虚构教材"))
        mobile.check("#includePage")
        first_page = mobile.input_value("#context")
        assert "第 1 页节选" in first_page and "封面" in first_page and "夹逼定理与估计误差" not in first_page
        assert mobile.locator("#context").evaluate("(node)=>node.value.length") <= 1200
        mobile.click("#ai .close")
        mobile.locator("#taskDetail").get_by_text("关闭").click()
        mobile.get_by_role("button",name="＋ 进度",exact=True).click()
        mobile.fill("#taskForm [name=title]","第一轮")
        mobile.fill("#taskForm [name=body]","虚构进度记录")
        mobile.fill("#taskForm [name=next_step]","接着复习边界判断")
        mobile.click("#taskSave")
        expect(mobile.locator(".taskNext")).to_contain_text("接着复习边界判断")
        assert mobile.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if len(sys.argv)>2:
            mobile.locator("#message").wait_for(state="hidden")
            mobile.set_viewport_size(dict(width=390,height=950))
            mobile.evaluate("window.scrollTo(0,0)")
            mobile.screenshot(path=sys.argv[2])
        for _ in range(70):
            if tasks["rev"]>=2:break
            mobile.wait_for_timeout(100)
        assert tasks["rev"]==2,errors
        pull(pc)
        state=pc.evaluate("""id=>api('/projects/view','POST',{task_id:id})""",task["id"])
        assert state["progress"] and state["progress"]["next_step"]=="接着复习边界判断",(state,pc.locator("#syncTaskInfo").text_content(),errors)
        assert sorted(e["kind"] for e in state["entries"])==["attempt","attempt","material","milestone","progress"]
        assert state["ability_changes"][0]["independent_days"]==1 and not errors,errors
        mobile.click('[data-tab="settings"]')
        pull(mobile)
        assert tasks["rev"]==2
        handset("backupTasks","{}")
        handset("restoreTasks","{}")
        recovered=json.loads(handset("cloudTasks","{}"))["rows"]
        assert len(recovered)==12 and sum(r.get("status")=="paused" for r in recovered)==1
        assert len({r["id"] for r in recovered})==12
        assert sum(r.get("milestone_state")=="active" for r in recovered)==2
        assert sum(r.get("edition")=="第三版" for r in recovered)==2
        print("PASS separate opt-in, desktop PDF -> mobile page and AI preview, mobile next step -> desktop, idle")
        pc.evaluate("""() => api('/memories','POST',{
          text:'虚构目标',topic:'摄影',subject:'self',kind:'goal',occurred_on:'2025-01-01',fact_key:'profile.target'
        })""")
        pc.click("#refresh")
        pc.get_by_role("button",name="个人档案",exact=True).click()
        pc.locator("#portrait .profileItem").get_by_text("虚构目标",exact=True).click()
        assert pc.input_value('[name="fact_key"]')=="profile.target"
        print("PASS edit, delete, re-login, desktop backup -> phone, second deletion, phone backup -> desktop, stable revision, profile inspection")
    finally:
        browser.close()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    jar = Path(sys.argv[1]).resolve()
    src = ROOT / "android/src/app/shiyi/memory"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        tmp = Path(folder)
        subprocess.run(["javac","-encoding","UTF-8","-cp",jar,"-d",tmp,ROOT/"android/SyncProbe.java",
                       src/"Engine.java",src/"Archive.java",src/"TaskStore.java",src/"ReferenceStore.java"],check=True)
        with subprocess.Popen(["java","-cp",str(jar)+os.pathsep+folder,"app.shiyi.memory.SyncProbe",
                              tmp/"mobile.json"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              text=True,encoding="utf-8") as engine:
            test(tmp,pw.chromium.launch(channel="msedge",headless=True),engine)
