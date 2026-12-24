"""Headless task workspace checks. No real profile or existing database."""
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
from personal_memory.workspace import serve


def run(p, folder, url):
    errors=[]
    p.on("pageerror",lambda e: errors.append(str(e)))
    p.on("dialog",lambda d:d.accept())
    p.set_default_timeout(4500)
    p.goto(url)
    def click(label):
        p.get_by_role("button",name=label,exact=True).first.click()
    def fill(field,value):
        p.locator('.taskDialog [name="'+field+'"]').fill(value)
    p.locator("#taskNav").click()
    click("＋ 新建长任务")
    fill("title","模拟数学竞赛")
    fill("goal","争取一等奖，能独立说明定理适用条件")
    click("保存")
    click("＋ 记录进度")
    fill("title","第一轮 · 函数与极限")
    fill("body","完成连续性基础，下一次复习定理条件。")
    click("保存")
    click("记一次尝试")
    fill("title","题目 01 · 中值定理")
    fill("body","尝试套用定理，提示后检查了端点。")
    fill("approach","先求导再比较端点")
    fill("gap","漏掉闭区间上的连续性")
    for key,value in dict(knowledge="中值定理",ability="识别前提",method="构造辅助函数",family="端点相等").items():
        fill(key,value)
    p.locator('.taskDialog select[name=stage]').select_option("提示后完成")
    click("保存")
    p.locator(".taskRow .tGap").wait_for()
    click("从这题接续")
    prompt=p.locator(".taskDialog textarea").input_value()
    assert '"entry_id":' in prompt and '"entry_version":1' in prompt
    assert "中值定理" not in prompt and "漏掉" not in prompt
    click("关闭")
    p.locator(".taskDialog").wait_for(state="detached")
    click("任务设置")
    click_names=p.get_by_text("任务内的同义标签 · 可选",exact=True)
    click_names.click()
    fill("label_rules","方法：构造辅助函数、搭桥函数")
    click("保存")
    p.locator(".taskDialog").wait_for(state="detached")
    click("记一次尝试")
    p.locator("#taskOptions-method option[value='构造辅助函数']").wait_for(state="attached")
    click("取消")
    term=p.locator(".tSearch input")
    term.fill("搭桥函数")
    term.press("Enter")
    p.get_by_text("检索别名 · 搭桥函数",exact=True).wait_for()
    click("清除")
    click("方法 · 构造辅助函数")
    p.locator(".tFilters").get_by_text("方法 · 构造辅助函数",exact=False).wait_for()
    click("能力 · 识别前提")
    p.locator(".tFilters button").nth(1).wait_for()
    click("清除")
    pdf=folder/"lecture.pdf"
    aux=p.context.new_page()
    aux.set_content("<p>Cover</p><p style='break-before:page'>Continuity on closed intervals.</p>")
    aux.pdf(path=pdf)
    aux.close()
    click("导入资料")
    p.locator('.taskDialog [type=file]').set_input_files(pdf)
    p.get_by_text("请核对后保存",exact=False).wait_for()
    assert "Continuity" in p.locator('.taskDialog [name=body]').input_value()
    fill("title","参考讲义")
    fill("edition","第三版")
    fill("valid_until","2099-12-31")
    click("保存")
    p.locator(".tText").filter(has_text="参考讲义").wait_for()
    q=p.locator(".tSearch input")
    q.fill("continuity")
    q.press("Enter")
    p.get_by_text("第 2 页 · 段 1").wait_for()
    click("从这段接续")
    prompt=p.locator(".taskDialog textarea").input_value()
    assert '"part":"2.1"' in prompt and "Continuity" not in prompt
    click("关闭")
    p.locator(".taskDialog").wait_for(state="detached")
    click("清除")
    click("连接对话")
    assert "task_open" in p.locator('.taskDialog textarea').input_value()
    click("关闭")
    p.locator(".taskDialog").wait_for(state="detached")
    p.locator(".taskRow").nth(2).wait_for()
    p.get_by_text("版本 · 第三版").wait_for()
    p.locator(".tTrail").filter(has_text="漏掉闭区间").wait_for()
    click("加里程碑")
    fill("title","第一阶段")
    fill("body","能独立证明中值定理")
    fill("due_on","2027-04-01")
    p.locator('.taskDialog select[name=milestone_state]').select_option("active")
    click("保存")
    p.locator(".tPanel button").filter(has_text="第一阶段").click()
    assert p.locator('.taskDialog [name=due_on]').input_value()=="2027-04-01"
    click("取消")
    p.locator(".taskDialog").wait_for(state="detached")
    p.locator(".tTabs button").first.click()
    p.locator(".taskRow").nth(3).wait_for()
    if len(sys.argv)>1 and sys.argv[0].endswith("check_projects.py"):
        p.locator("#toast").wait_for(state="hidden")
        p.screenshot(path=sys.argv[1],full_page=True)
    for width in (1200,390):
        p.set_viewport_size(dict(width=width,height=900))
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
    p.set_viewport_size(dict(width=1200,height=900))
    click("任务设置")
    click("删除")
    p.get_by_text("我的任务",exact=True).wait_for()
    assert not errors,errors
    print("PASS task editor, alias search, label options, stage, PDF page search, context prompt, responsive layout, delete")


if __name__=="__main__":
    with TemporaryDirectory() as temp, serve(Path(temp)/"test.db") as server, sync_playwright() as pw:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        browser=pw.chromium.launch(channel="msedge",headless=True)
        try:
            run(browser.new_context(viewport=dict(width=1280,height=850)).new_page(),Path(temp),server.link)
        finally:
            browser.close()
            server.shutdown()
            thread.join()
