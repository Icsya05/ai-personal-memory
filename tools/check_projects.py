"""Headless task workspace checks. No real profile or existing database."""
import argparse
import json
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
from personal_memory.workspace import serve
from tools.check_windows import process


def run(p, folder, url, screenshot=None):
    errors=[]
    p.on("pageerror",lambda e: errors.append(str(e)))
    p.on("dialog",lambda d:d.accept())
    p.set_default_timeout(4500)
    p.add_init_script("""(() => {
      window.testCopies = [];
      Object.defineProperty(navigator, 'clipboard', {value: {
        writeText: async text => window.testCopies.push(text),
      }});
    })()""")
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
    fill("body","进度正文哨兵：完成连续性基础。")
    fill("next_step","先核对定理条件")
    click("保存")
    click("记一次尝试")
    fill("title","题目 01 · 中值定理")
    fill("body","尝试套用定理，提示后检查了端点。")
    fill("approach","先求导再比较端点")
    fill("gap","漏掉闭区间上的连续性")
    for key,value in dict(knowledge="中值定理",ability="限时口试",method="构造辅助函数",family="端点相等").items():
        fill(key,value)
    p.locator('.taskDialog select[name=stage]').select_option("提示后完成")
    click("保存")
    p.locator(".taskRow .tGap").wait_for()
    click("从这题接续")
    preview=p.get_by_role("textbox",name="接续指令预览")
    preview.wait_for()
    p.get_by_text("可编辑预览，再复制。",exact=True).wait_for()
    prompt=preview.input_value()
    assert '"entry_id":' in prompt and '"entry_version":1' in prompt
    assert all(text in prompt for text in ("题目 01 · 中值定理","提示后完成 · 限时口试",
                                            "漏掉闭区间上的连续性","先核对定理条件"))
    assert all(text not in prompt for text in ("尝试套用定理","先求导再比较端点","构造辅助函数"))
    assert p.evaluate("document.querySelector('.taskDialog textarea').dispatchEvent(new Event('copy', {cancelable:true}))") is False
    ref=json.loads(prompt.split("参数为 ",1)[1].split("。",1)[0])
    p.evaluate("""async ref => {
      const old=await api('/projects/read','POST',{task_id:ref.task_id,id:ref.entry_id});
      await api('/projects/entry','PATCH',{...old, body:old.body+'。修订'});
    }""",ref)
    click("复制预览")
    p.get_by_text("无法核对任务或记录，请重新打开预览。",exact=True).wait_for()
    assert p.evaluate("window.testCopies.length")==0,"已修改条目仍能从旧预览复制"
    click("关闭")
    p.locator(".taskDialog").wait_for(state="detached")
    click("刷新")
    click("从这题接续")
    p.get_by_text("可编辑预览，再复制。",exact=True).wait_for()
    prompt=preview.input_value()
    p.get_by_text("粘贴后对方可见；撤销连接不能收回已发文字。",exact=False).wait_for()

    def hold_copy():
        held=[]
        route_pattern="**/projects/handoff"
        p.route(route_pattern, lambda route:held.append(route), times=1)
        with p.expect_request(route_pattern):
            click("复制预览")
        assert p.get_by_role("button",name="复制预览").is_disabled()
        assert len(held)==1
        return held[0]

    delayed=hold_copy()
    preview.fill(prompt+"\n这一轮请先问我一个问题。")
    delayed.continue_()
    p.get_by_text("预览文字已编辑，请确认后重新复制。",exact=True).wait_for()
    assert p.evaluate("window.testCopies")==[]
    delayed=hold_copy()
    click("关闭")
    with p.expect_response("**/projects/handoff"):
        delayed.continue_()
    p.locator(".taskDialog").wait_for(state="detached")
    click("从这题接续")
    p.get_by_text("可编辑预览，再复制。",exact=True).wait_for()
    assert p.evaluate("window.testCopies")==[]
    click("只复制定位指令")
    p.locator(".taskDialog").wait_for(state="detached")
    locator,=p.evaluate("window.testCopies.splice(0)")
    assert all(text in locator for text in ("task_open","task_recall","task_add",'"entry_version":2'))
    assert all(text not in locator for text in ("争取一等奖","先核对定理条件","进度正文哨兵","漏掉闭区间","题目 01",
                                                 "限时口试","提示后完成"))
    click("从这题接续")
    p.get_by_text("可编辑预览，再复制。",exact=True).wait_for()
    preview.fill(prompt+"\n这一轮请先问我一个问题。")
    click("复制预览")
    p.locator(".taskDialog").wait_for(state="detached")
    assert p.evaluate("window.testCopies")==[prompt+"\n这一轮请先问我一个问题。"]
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
    click("能力 · 限时口试")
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
    fill("source","合成讲义原书")
    fill("valid_until","2099-12-31")
    click("保存")
    p.locator(".tText").filter(has_text="参考讲义").wait_for()
    q=p.locator(".tSearch input")
    q.fill("continuity")
    q.press("Enter")
    p.get_by_text("第 2 页 · 段 1").wait_for()
    click("从这段接续")
    p.get_by_text("可编辑预览，再复制。",exact=True).wait_for()
    prompt=preview.input_value()
    assert '"part":"2.1"' in prompt and "Continuity" not in prompt and "Cover" not in prompt
    include=p.get_by_role("checkbox",name="附上当前页节选")
    assert not include.is_checked()
    include.check()
    p.get_by_text("请检查即将复制的页码、节选与出处。",exact=True).wait_for()
    selected=preview.input_value()
    assert all(text in selected for text in ("第 2 页节选","Continuity","合成讲义原书"))
    assert "Cover" not in selected
    preview.fill(selected+"\n保留手动修改。")
    include.click()
    p.get_by_text("已保留手动编辑。要调整附页，请关闭后重新预览。",exact=True).wait_for()
    assert include.is_checked() and preview.input_value()==selected+"\n保留手动修改。"
    click("复制预览")
    p.locator(".taskDialog").wait_for(state="detached")
    assert p.evaluate("window.testCopies").pop()==selected+"\n保留手动修改。"
    click("从这段接续")
    p.get_by_text("可编辑预览，再复制。",exact=True).wait_for()
    include.check()
    p.get_by_text("请检查即将复制的页码、节选与出处。",exact=True).wait_for()
    ref=json.loads(prompt.split("参数为 ",1)[1].split("。",1)[0])
    p.evaluate("""async ref => {
      const old=await api('/projects/read','POST',{task_id:ref.task_id,id:ref.entry_id});
      await api('/projects/entry','PATCH',{...old, valid_until:'2020-01-01',occurred_on:'2020-01-01'});
    }""",ref)
    click("复制预览")
    p.get_by_text("无法核对任务或记录，请重新打开预览。",exact=True).wait_for()
    assert p.evaluate("window.testCopies.length")==2
    click("关闭")
    p.locator(".taskDialog").wait_for(state="detached")
    p.evaluate("""async ref => {
      const old=await api('/projects/read','POST',{task_id:ref.task_id,id:ref.entry_id});
      await api('/projects/entry','PATCH',{...old, valid_until:'2099-12-31'});
    }""",ref)
    click("清除")
    click("连接对话")
    p.get_by_text("可编辑预览，再复制。",exact=True).wait_for()
    assert "task_open" in preview.input_value()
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
    if screenshot:
        p.locator("#toast").wait_for(state="hidden")
        p.screenshot(path=screenshot,full_page=True)
    for width in (1200,390):
        p.set_viewport_size(dict(width=width,height=900))
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
    p.set_viewport_size(dict(width=1200,height=900))
    click("任务设置")
    click("删除")
    p.get_by_text("我的任务",exact=True).wait_for()
    assert not errors,errors
    print("PASS task editor, alias search, label options, stage, PDF page search, handoff notice, locator-only, pending-copy edit/close, stale refusal, selected page and expiry, responsive layout, delete")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("screenshot",nargs="?")
    parser.add_argument("--packaged",type=Path,help="Unpacked Windows bundle containing MemoryMCP.exe")
    args=parser.parse_args()
    with TemporaryDirectory() as temp, sync_playwright() as pw:
        folder=Path(temp)
        browser=pw.chromium.launch(channel="msedge",headless=True)
        try:
            page=browser.new_context(viewport=dict(width=1280,height=850)).new_page()
            if args.packaged:
                with process(args.packaged.resolve()/"MemoryMCP.exe","--no-browser","--db",str(folder/"test.db")) as ui:
                    run(page,folder,ui.stdout.readline().decode().strip(),args.screenshot)
            else:
                with serve(folder/"test.db") as server:
                    thread=threading.Thread(target=server.serve_forever,daemon=True)
                    thread.start()
                    try:
                        run(page,folder,server.link,args.screenshot)
                    finally:
                        server.shutdown()
                        thread.join()
        finally:
            browser.close()
