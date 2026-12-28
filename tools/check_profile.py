"""Check dated profile details in Edge on a synthetic local workspace."""
from datetime import date, datetime, time, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from personal_memory import store
from personal_memory.workspace import OWNER, Library, serve


class FixtureDate(date):
    current=date(2026,7,15)

    @classmethod
    def today(cls):
        return cls.current


def run(page,link):
    def day(value):
        FixtureDate.current=value
        page.clock.set_fixed_time(datetime.combine(value,time(12),timezone.utc))

    day(date(2026,7,15))
    page.goto(link)
    page.get_by_role("button",name="个人档案",exact=True).click()
    cards=page.locator("#portrait")
    timed=cards.get_by_role("button").filter(has_text="临时时间十分钟")
    expect(timed).to_contain_text("有效至 2026-07-15（含当天）")
    timed.click()
    editor=page.locator("#editor")
    expect(editor.get_by_text("有效至（含当天，可选）",exact=True)).to_be_visible()
    editor.get_by_text("核对较早的长期记录",exact=True).click()
    info=editor.locator("#profileBaseline")
    expect(info).to_contain_text("常态每晚一小时")
    expect(info).to_contain_text("2026-07-14")
    expect(info).to_contain_text("合成记录者")
    expect(info).to_contain_text("AI 可见范围由授权决定")
    expect(info).not_to_contain_text("另一主题的旧安排")
    editor.get_by_role("button",name="关闭",exact=True).click()

    page.locator("#rows").get_by_text("没有较早记录的短期目标",exact=True).click()
    expect(editor.locator("#profileBaseline")).to_be_hidden()
    editor.get_by_role("button",name="关闭",exact=True).click()

    day(date(2026,7,16))
    page.reload()
    page.get_by_role("button",name="个人档案",exact=True).click()
    expect(cards.get_by_text("常态每晚一小时",exact=True)).to_be_visible()
    expect(cards.get_by_text("临时时间十分钟",exact=True)).to_have_count(0)


if __name__=="__main__":
    with TemporaryDirectory() as temp, patch.object(store,"date",FixtureDate), sync_playwright() as pw:
        path=Path(temp)/"synthetic.db"
        lib=Library(path)
        grant=lib.grant(dict(name="合成记录者",role="writer",scope="selected"))
        writer=lib.authorize(grant["config"]["env"]["MEMORY_TOKEN"])
        base=dict(topic="天琴练习",kind="time",subject="self",fact_key="profile.time")
        lib.create(dict(base,source_id="a",text="常态每晚一小时",occurred_on="2026-07-14"),writer)
        lib.create(dict(base,source_id="b",text="临时时间十分钟",occurred_on="2026-07-15",
                        valid_until="2026-07-15"),OWNER)
        lib.create(dict(base,source_id="elsewhere",topic="另一项练习",text="另一主题的旧安排",
                        occurred_on="2026-07-13"),OWNER)
        lib.create(dict(base,source_id="c",kind="goal",fact_key="profile.target",
                        text="没有较早记录的短期目标",occurred_on="2026-07-15",
                        valid_until="2026-07-15"),OWNER)
        with serve(path) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                browser=pw.chromium.launch(channel="msedge",headless=True)
                try:
                    run(browser.new_page(timezone_id="UTC"),server.link)
                finally:
                    browser.close()
            finally:
                server.shutdown()
                thread.join()
    print("PASS inclusive expiry, exact prior record source, lack of prior evidence, and next-day portrait")
