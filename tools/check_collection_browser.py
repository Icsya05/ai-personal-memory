"""Isolated browser acceptance for collection links and task-only lifecycle."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import sys
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from personal_memory.workspace import Library,serve
from playwright.sync_api import sync_playwright,expect

def case(browser,width):
    with TemporaryDirectory() as tmp:
        db=Path(tmp)/'fixture.db'
        lib=Library(db)
        task=lib.dispatch('POST','/projects',dict(title='展览计划',goal='交付导览'))
        server=serve(db);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        context=browser.new_context(viewport={'width':width,'height':950})
        page=context.new_page();errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('dialog',lambda d:d.accept())
        origin=urlsplit(server.link).netloc
        page.route('**/*',lambda route:route.continue_() if urlsplit(route.request.url).netloc==origin else route.abort())
        try:
            page.goto(server.link)
            if width<=860:page.get_by_role('button',name='切换侧栏').click()
            page.locator('#taskNav').click()
            page.locator('.tCard').filter(has_text='展览计划').click()
            page.get_by_role('button',name='＋ 记录并关联记忆').click()
            dialog=page.locator('dialog.taskDialog').last
            dialog.locator('[name=text]').fill('合成记录：已经完成路线核查')
            dialog.get_by_role('button',name='保存',exact=True).click()
            expect(page.locator('.taskRow').filter(has_text='已经完成路线核查')).to_be_visible()
            page.locator('.taskRow').filter(has_text='已经完成路线核查').get_by_role('button',name='仅任务期间有效').click()
            expect(page.locator('.taskRow').filter(has_text='已经完成路线核查')).to_contain_text('仅任务期间有效')
            lib.dispatch('PATCH','/projects',dict(task,status='done'))
            page.evaluate('async()=>await refresh()')
            expect(page.locator('.taskRow').filter(has_text='已经完成路线核查')).to_contain_text('任务结束，已失效')
            with lib.connection() as dbh:
                assert dbh.execute('SELECT inactive FROM memory_task_only').fetchone()[0]==1
                assert dbh.execute('SELECT count(*) FROM memories WHERE deleted=0').fetchone()[0]==1
            lib.dispatch('PATCH','/projects',dict(task,status='active',version=2))
            page.evaluate('async()=>await refresh()')
            expect(page.locator('.taskRow').filter(has_text='已经完成路线核查')).to_contain_text('仅任务期间有效')
            assert not errors,errors
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            print(f'PASS {width}px: create ordinary memory, link, expire, retain and reopen')
        finally:
            context.close();server.shutdown();server.server_close();thread.join()

if __name__=='__main__':
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=sys.argv[1],headless=True)
        try:
            for width in (1440,390):case(browser,width)
        finally:browser.close()
