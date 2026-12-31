"""Actual Chromium exercise: a verified-version notice is not an editor modal."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit
from playwright.sync_api import expect, sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from personal_memory.workspace import Library,serve

class SyntheticUpdater:
    def dispatch(self,verb,path,data):
        if path=="/update/info":
            return dict(current="0.7.0-preview.9",enabled=True,available=None,size=0,notice=False)
        if path=="/update/check":
            return dict(current="0.7.0-preview.9",enabled=True,available="0.7.0-preview.10",size=1024,notice=True)
        raise AssertionError(path)

with TemporaryDirectory() as folder, sync_playwright() as pw:
    db=Path(folder)/"synthetic.db"
    def record(title):
        Library(db).dispatch("POST","/memories",dict(topic=title,text=title,subject="self",kind="experience",occurred_on="2026-12-21"))
    record("合成初始记忆")
    with patch("personal_memory.workspace.updates.UpdateService",return_value=SyntheticUpdater()):
        server=serve(db)
    t=Thread(target=server.serve_forever,daemon=True);t.start()
    try:
        browser=pw.chromium.launch(executable_path=sys.argv[1],headless=True,args=["--no-sandbox"])
        page=browser.new_page()
        origin=urlsplit(server.link).netloc
        page.route("**/*",lambda r:r.continue_() if urlsplit(r.request.url).netloc==origin else r.abort())
        page.goto(server.link)
        notice=page.locator("#updateNotice")
        expect(notice).to_be_visible(timeout=7000)
        page.keyboard.press("Control+k")
        expect(page.locator("#query")).to_be_focused()
        record("合成后台新增记忆")
        expect(page.locator("#rows")).to_contain_text("合成后台新增记忆",timeout=10000)
        assert notice.is_visible(), "automatic refresh must not dismiss the update notice"
        page.locator("#new").click()
        editor=page.locator("#editor")
        expect(editor).to_be_visible()
        record("合成编辑期间新增")
        page.wait_for_timeout(4500)
        assert "合成编辑期间新增" not in page.locator("#rows").inner_text(), "editor modal must retain refresh protection"
        expect(editor).to_be_visible()
        browser.close()
        print("PASS nonmodal update notice preserves Ctrl+K, local revision refresh and real editor protection")
    finally:
        server.shutdown();server.server_close();t.join()
