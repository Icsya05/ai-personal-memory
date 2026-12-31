"""Run the owner task/profile pages with a temporary synthetic SQLite library."""
import argparse
from datetime import date, timedelta
import re
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from personal_memory.local_materials import MARKER
from personal_memory.workspace import Library, serve
from playwright.sync_api import expect, sync_playwright


def fixture(db, folder):
    lib = Library(db)
    today = date.today()
    now = today.isoformat()
    task = lib.dispatch("POST", "/projects", {
        "title": "社区展览导览", "goal": "目标隐私哨兵 · 交付可无障碍参观的路线",
    })["id"]

    def add(kind, title, body, **fields):
        return lib.dispatch("POST", "/projects/entry", dict(
            task_id=task, kind=kind, occurred_on=now, title=title, body=body, **fields))

    complete = "安排实地核对。\n\n【完成依据】\n完工依据哨兵 · 已由同伴复核净宽。"
    add("milestone", "完成入口测量", complete, milestone_state="done", due_on="2030-01-01")
    legacy = add("milestone", "历史阶段无凭据", "旧版导入，无依据", milestone_state="planned", due_on="2030-01-02")
    with lib.connection(write=True) as connection:
        connection.execute("UPDATE project_entries SET milestone_state='done' WHERE id=?", (legacy["id"],))
    add("milestone", "实地复测转角", "复测转角", milestone_state="active", due_on="2030-01-03")
    add("milestone", "复核大字版", "黑白打印后复核", milestone_state="planned", due_on="2030-01-04")
    add("milestone", "归档试走记录", complete, milestone_state="done", due_on="2030-01-05")
    add("milestone", "交付组内验收", "待验收", milestone_state="planned", due_on="2030-01-06")
    add("milestone", "尚未采纳建议", "【AI 建议】\n不应挤占阶段路线", milestone_state="active", due_on="2030-01-01")
    add("progress", "二号厅进度", "进度正文哨兵", next_step="下次起点哨兵")
    library_state = lib.dispatch("GET", "/state", {})
    assert len(library_state["memories"]) == 0

    def memory(topic, text, kind, **fields):
        return lib.dispatch("POST", "/memories", dict(
            {"topic": topic, "text": text, "kind": kind, "subject": "self", "occurred_on": now}, **fields))

    linked = memory("现场观察", "关联私密正文哨兵", "skill")
    lib.dispatch("POST", "/projects/entry", {
        "task_id": task, "kind": "link", "occurred_on": now,
        "ref_id": linked["id"], "ref_version": linked["version"],
    })
    for i in range(7):
        memory(f"合成练习{i+1}", f"画像正文哨兵{i+1}", "goal" if i % 2 else "skill")
    memory("过期主题", "过期哨兵", "constraint", occurred_on=(today-timedelta(days=3)).isoformat(),
           valid_until=(today-timedelta(days=1)).isoformat())
    memory("未来主题", "未来哨兵", "goal", occurred_on=(today+timedelta(days=1)).isoformat())
    memory("他人主题", "他人哨兵", "goal", subject="other")
    folder.mkdir()
    (folder / "无障碍清单.md").write_text("原文件私密正文哨兵", encoding="utf-8")
    lib.dispatch("POST", "/projects/local-materials/bind", {"task_id":task, "path":str(folder)})
    add("material", "无障碍清单.md", MARKER)
    add("material", "复测路线.pdf", MARKER, source="https://example.com/fixture.pdf")
    return lib, task


def browser_case(browser, link, width, output):
    errors = []
    context = browser.new_context(viewport={"width":width, "height":970},
                                  permissions=["clipboard-read", "clipboard-write"])
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(error))
    origin = urlsplit(link).netloc
    page.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).netloc==origin else route.abort())
    page.goto(link)

    def nav(name):
        if width <= 860:
            page.get_by_role("button", name="切换侧栏").click()
        page.get_by_role("button", name=name).first.click()

    def fits():
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width

    nav("长任务")
    page.locator(".tCard").filter(has_text="社区展览导览").click()
    page.get_by_role("heading", name="里程碑路线").wait_for()
    route = page.locator(".fdPhases")
    expect(route.locator(".fdNumber")).to_have_text("2")
    expect(route.locator(".fdMetrics > span")).to_have_text("/ 6 项有据完成")
    expect(route).to_contain_text("1 项完成记录待核实")
    expect(route.locator(".fdStep")).to_have_count(4)
    expect(route).not_to_contain_text("尚未采纳建议")
    expect(page.locator(".fdRail")).to_contain_text("现场观察")
    expect(page.locator(".fdRail")).to_contain_text("本机已有")
    expect(page.locator(".fdRail")).to_contain_text("可按链接补齐")
    expect(page.locator(".fdRail")).not_to_contain_text("原文件私密正文哨兵")
    fits()
    if output:
        page.screenshot(path=str(output/f"task-{width}.png"))
    route.get_by_role("button", name="完成入口测量 有据完成").click()
    detail = page.locator(".fdStageDialog")
    expect(detail).to_contain_text("完工依据哨兵")
    detail.get_by_role("button", name="关闭").click()
    route.get_by_role("button", name="下一页").click()
    expect(route).to_contain_text("第 2 / 2 页")
    expect(route.locator(".fdStep")).to_have_count(2)
    expect(route).to_contain_text("归档试走记录")
    route.get_by_role("button", name="上一页").click()
    expect(route).to_contain_text("第 1 / 2 页")
    route.get_by_role("button", name="分享进度").click()
    share = page.locator(".fdShare")
    preview = share.get_by_role("textbox", name="待分享文字")
    expect(preview).to_have_value("长任务进度\n2 / 6 项有据完成")
    share.get_by_label("附上任务名称").check()
    expect(preview).to_have_value(re.compile("社区展览导览"))
    expect(preview).not_to_have_value(re.compile("隐私哨兵|资料|进度正文|下次起点|完工依据"))
    share.get_by_label("附上任务名称").uncheck()
    share.get_by_role("button", name="复制摘要").click()
    expect(share.get_by_role("status")).to_have_text("已复制摘要。")
    assert page.evaluate("navigator.clipboard.readText()") == "长任务进度\n2 / 6 项有据完成"
    if output and width==390:
        page.screenshot(path=str(output/"share-390.png"))
    share.get_by_role("button",name="关闭").click()
    page.locator(".fdRail").get_by_role("button",name="现场观察").click()
    expect(page.locator("#editor [name=topic]")).to_have_value("现场观察")
    page.locator("#editor").evaluate("(dialog) => dialog.close()")

    nav("个人档案")
    portrait=page.locator("#portrait")
    expect(portrait.locator(".fdNumber")).to_have_text("8")
    expect(portrait).to_contain_text("条当前有效本人记录")
    expect(portrait.locator(".fdRecord")).to_have_count(6)
    expect(portrait).not_to_contain_text("过期哨兵")
    expect(portrait).not_to_contain_text("未来哨兵")
    expect(portrait).not_to_contain_text("他人哨兵")
    fits()
    if output:
        page.screenshot(path=str(output/f"profile-{width}.png"))
    portrait.get_by_role("button",name="能力观察 5").click()
    expect(portrait.locator(".fdRecord")).to_have_count(5)
    portrait.get_by_role("button",name="分享画像摘要").click()
    expect(preview).to_have_value("画像记录摘要\n有效本人记录 8 条")
    share.get_by_label("附上类别统计").check()
    expect(preview).to_have_value(re.compile("能力观察 5 条"))
    expect(preview).not_to_have_value(re.compile("现场观察|哨兵|合成练习"))
    assert not errors, errors
    print(f"PASS {width}px: evaluated live stages and paging, authority-backed links/files, profile and private share.")
    context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", type=Path, required=True)
    parser.add_argument("--screenshots", type=Path)
    args=parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as temp:
        home=Path(temp)
        db=home/"fixture.db"
        fixture(db,home/"synthetic-docs")
        service=serve(db)
        thread=Thread(target=service.serve_forever,daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=str(args.chromium),headless=True)
                for width in (1440,390,320):
                    browser_case(browser,service.link,width,args.screenshots)
                browser.close()
        finally:
            service.shutdown()
            service.server_close()
            thread.join()


if __name__ == "__main__":
    main()
