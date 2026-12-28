"""Check recovery from lost MCP configuration in the packaged Windows UI."""
import argparse
from contextlib import contextmanager
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib

from playwright.sync_api import expect, sync_playwright

from tools.check_windows import process


@contextmanager
def connect(config):
    with process(config["command"], *config["args"], env=config["env"]) as child:
        def rpc(method, **params):
            request=dict(jsonrpc="2.0",method=method,params=params)
            if method!="notifications/initialized":
                request["id"]=1
            child.stdin.write((json.dumps(request)+"\n").encode())
            child.stdin.flush()
            if "id" in request:
                return json.loads(child.stdout.readline())["result"]

        rpc("initialize",protocolVersion="2025-06-18",capabilities={},
            clientInfo={"name":"connection-recovery-fixture","version":"1"})
        rpc("notifications/initialized")
        yield rpc


def run(page, url, db, bridge):
    def click(name, root=page):
        root.get_by_role("button",name=name,exact=True).click()

    dialog=page.locator("#grant")
    export=page.locator("#secret")
    grants=page.locator("#grants")

    def add(role):
        click("添加连接")
        dialog.locator('[name="name"]').fill("合成学习连接")
        dialog.locator('[name="role"]').select_option(role)

    def config():
        page.locator("#format").select_option("json")
        raw=json.loads(page.locator("#config").input_value())["mcpServers"]
        page.locator("#format").select_option("toml")
        assert tomllib.loads(page.locator("#config").input_value())["mcp_servers"]==raw
        entry,=raw.values()
        assert Path(entry["command"])==bridge and entry["args"]==[str(db)]
        return entry

    def recall(rpc):
        return rpc("tools/call",name="recall",arguments=dict(query="合成课表",topic="合成课表"))

    page.on("dialog",lambda dialog:dialog.accept())
    page.set_default_timeout(7500)
    page.goto(url)
    click("AI 连接")
    add("writer")
    click("生成配置",dialog)
    expect(export).to_be_visible()
    old=config()
    page.keyboard.press("Escape")
    expect(export).to_be_hidden()
    expect(page.locator("#config")).to_have_value("")
    expect(grants.get_by_text("合成学习连接",exact=True)).to_have_count(1)

    with connect(old) as writer:
        made=writer("tools/call",name="remember",arguments=dict(topic="合成课表",subject="self",source_id="kept",
                    text="合成课表每天留十分钟",occurred_on=date.today().isoformat()))
        assert not made["isError"]
        add("reader")
        with page.expect_response(lambda r:r.url.endswith("/connections") and r.request.method=="POST") as duplicate:
            click("生成配置",dialog)
        assert duplicate.value.status==409
        expect(dialog).to_be_visible()
        expect(export).to_be_hidden()
        feedback=dialog.get_by_role("alert")
        expect(feedback).to_contain_text("若遗失旧配置")
        expect(feedback).to_contain_text("撤销同名连接")
        expect(feedback).to_contain_text("重新授权")
        expect(dialog.locator('[name="name"]')).to_have_value("合成学习连接")
        assert not recall(writer)["isError"]
        expect(grants.get_by_text("合成学习连接",exact=True)).to_have_count(1)

        click("取消",dialog)
        click("撤销",grants)
        expect(grants.get_by_text("合成学习连接",exact=True)).to_have_count(0)
        assert recall(writer)["isError"]
        add("reader")
        expect(feedback).to_be_hidden()
        click("生成配置",dialog)
        expect(export).to_be_visible()
        renewed=config()
        assert renewed["env"]["MEMORY_TOKEN"]!=old["env"]["MEMORY_TOKEN"]
        click("完成",export)
        assert recall(writer)["isError"]

    with connect(renewed) as reader:
        assert "remember" not in {tool["name"] for tool in reader("tools/list")["tools"]}
        initial=recall(reader)
        assert not initial["isError"]
        assert json.loads(initial["content"][0]["text"])["evidence"]==[]
        click("全部记忆")
        page.locator("#rows").get_by_text("合成课表每天留十分钟",exact=True).click()
        page.locator("#sharing").get_by_role("checkbox",name="合成学习连接",exact=True).check()
        click("保存修改",page.locator("#editor"))
        expect(page.locator("#editor")).to_be_hidden()
        result=recall(reader)
        assert not result["isError"] and "合成课表每天留十分钟" in str(result)
    print("PASS lost config conflict, durable recovery instructions, same-name reissue, revoke, and explicit re-share")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle",type=Path)
    args=parser.parse_args()
    bridge=args.bundle.resolve()/"MemoryMCP.exe"
    with TemporaryDirectory() as directory, sync_playwright() as pw:
        db=Path(directory)/"synthetic-local.db"
        browser=pw.chromium.launch(channel="msedge",headless=True)
        try:
            with process(bridge,"--no-browser","--db",str(db)) as ui:
                run(browser.new_page(),ui.stdout.readline().decode().strip(),db,bridge)
        finally:
            browser.close()
