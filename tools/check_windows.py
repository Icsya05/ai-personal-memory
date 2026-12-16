"""Exercise an unpacked preview with a clean database, Edge and a real stdio child."""
import asyncio
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import tomllib
from contextlib import contextmanager
from zipfile import ZipFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from playwright.sync_api import sync_playwright


@contextmanager
def process(command, *args, env=None):
    with tempfile.TemporaryFile() as log, subprocess.Popen(
        [str(command), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
        env={**os.environ, **(env or {})}, creationflags=subprocess.CREATE_NO_WINDOW,
    ) as child:
        timeout = threading.Timer(60, child.kill)
        timeout.start()
        try:
            yield child
        finally:
            timeout.cancel()
            if env is None:
                child.terminate()
            child.stdin.close()
            try:
                status = child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                raise
            log.seek(0)
            errors = log.read().decode(errors="replace")
            assert not errors, errors
            if env is not None:
                assert status == 0, status


def exercise(page, folder, db):
    bridge = folder / "MemoryMCP.exe"
    assert (folder / "拾忆.exe").is_file()
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("dialog", lambda dialog: dialog.accept())
    page.set_default_timeout(6000)

    def click(name):
        page.get_by_role("button", name=name, exact=True).first.click()

    with process(bridge, "--no-browser", "--db", str(db)) as ui:
        page.goto(ui.stdout.readline().decode().strip())
        click("AI 连接")
        click("添加连接")
        page.locator('[name="name"]').fill("测试助手")
        page.locator('[name="role"]').select_option("writer")
        click("生成配置")
        page.locator("#config").wait_for()
        raw = json.loads(page.locator("#config").input_value())["mcpServers"]
        page.locator("#format").select_option("toml")
        assert tomllib.loads(page.locator("#config").input_value())["mcp_servers"] == raw
        config, = raw.values()
        assert Path(config["command"]) == bridge
        assert config["args"] == [str(db)]
        click("完成")
        page.get_by_text("尚无成功调用", exact=True).wait_for()

        with process(bridge, *config["args"], env=config["env"]) as ai:
            def rpc(method, **params):
                request = dict(jsonrpc="2.0", method=method, params=params)
                if method != "notifications/initialized":
                    request["id"] = 1
                ai.stdin.write((json.dumps(request) + "\n").encode())
                ai.stdin.flush()
                if "id" in request:
                    return json.loads(ai.stdout.readline())["result"]

            def recall():
                return rpc("tools/call", name="recall", arguments={"query": "旅行"})

            rpc("initialize", protocolVersion="2025-06-18", capabilities={},
                clientInfo={"name": "preview-check", "version": "1"})
            rpc("notifications/initialized")
            result = rpc("tools/call", name="remember", arguments=dict(
                topic="旅行", subject="self", source_id="trip-1", text="想去看海", occurred_on="2026-12-01"))
            assert not result["isError"]
            page.locator("#grants").get_by_text("上次写入", exact=False).wait_for(timeout=12000)
            click("全部记忆")
            page.get_by_text("想去看海", exact=True).first.click()
            page.locator('[name="text"]').fill("想去森林徒步")
            click("保存修改")
            page.get_by_text("想去森林徒步", exact=True).first.wait_for()
            response = recall()
            assert "森林徒步" in str(response) and "想去看海" not in str(response)
            expected = "hybrid" if len(sys.argv) > 2 else "keyword"
            assert json.loads(response["content"][0]["text"])["strategy"] == expected
            page.get_by_placeholder("搜索记忆").fill("森林徒步")
            page.get_by_placeholder("搜索记忆").press("Enter")
            mode = "本机向量 + 关键词" if expected == "hybrid" else "关键词"
            page.locator("#recap span").filter(has_text=mode).wait_for(timeout=15000)
            page.locator("#rows").get_by_text("想去森林徒步", exact=True).wait_for()
            click("返回普通搜索")
            click("AI 连接")
            click("撤销")
            page.get_by_role("button", name="撤销").wait_for(state="hidden")
            assert recall()["isError"]
            click("全部记忆")
            page.get_by_text("想去森林徒步", exact=True).first.click()
            click("删除")
            page.get_by_text("从第一条记忆开始", exact=True).wait_for()
            assert not errors, errors

        # The file must restore into a clean library and keep the authorizations revoked.
        click("新建记忆")
        page.locator('[name="topic"]').fill("备份试验")
        page.locator('[name="text"]').fill("我喜欢雨后的森林。")
        click("保存记忆")
        page.get_by_text("我喜欢雨后的森林。",exact=True).first.wait_for()
        click("备份与恢复")
        page.wait_for_function("document.querySelector('#sourceSelect').options.length>1")
        page.locator("#exportPass").fill("synthetic-green-tea")
        page.locator("#repeatPass").fill("synthetic-green-tea")
        with page.expect_download() as download:
            click("下载加密副本")
        archive = db.with_suffix(".shiyi")
        download.value.save_as(archive)
        assert archive.read_bytes().startswith(b"SHIYI-W1")
        page.locator("#disk .close").click()
        page.get_by_text("我喜欢雨后的森林。",exact=True).first.click()
        click("删除")
        page.get_by_text("从第一条记忆开始",exact=True).wait_for()
        click("备份与恢复")
        click("恢复记忆")
        page.locator("#archiveInput").set_input_files(archive)
        page.locator("#importPass").fill("synthetic-green-tea")
        click("验证并预览")
        page.locator("#backupSummary").filter(has_text="1 条记忆").wait_for()
        click("用此版本恢复")
        page.get_by_text("我喜欢雨后的森林。",exact=True).first.wait_for()
        assert not errors, errors

        source = db.with_suffix(".json")
        url = "https://app.notion.com/p/" + "a" * 32
        source.write_text(json.dumps([dict(url=url, topic="版画", text="我喜欢木刻。",
                                           occurred_on="2026-12-04", kind="preference")]), encoding="utf-8")
        subprocess.run([sys.executable, "-m", "personal_memory.notion_import", str(source), "--db", str(db)],
                       cwd=Path(__file__).resolve().parents[1], check=True)
        click("刷新")
        click("Notion 导入")
        page.locator("#rows").get_by_text("版画", exact=True).click()
        link = page.get_by_role("link", name="查看 Notion 原页")
        assert link.get_attribute("href") == url and link.get_attribute("rel") == "noopener noreferrer"
        page.locator('[name="text"]').fill("更喜欢木刻。")
        click("保存修改")
        page.get_by_text("更喜欢木刻。", exact=True).first.wait_for()
        assert page.locator("h1").inner_text() == "Notion 导入"
        click("我记录的")
        assert page.locator("#rows").get_by_text("版画", exact=True).count() == 0
        assert not errors, errors

        # New grants for two independent clients. Start both after the UI exits.
        click("AI 连接")
        configs = []
        for role, scope in (("writer", "selected"), ("reader", "all_self")):
            click("添加连接")
            page.locator('[name="name"]').fill(role)
            page.locator('[name="role"]').select_option(role)
            page.locator('[name="scope"]').select_option(scope)
            click("生成配置")
            page.locator("#config").wait_for()
            page.locator("#format").select_option("json")
            entry, = json.loads(page.locator("#config").input_value())["mcpServers"].values()
            configs.append(StdioServerParameters(**entry))
            click("完成")
        return configs


async def independent_clients(writer, reader):
    async with stdio_client(writer) as streams, ClientSession(*streams) as client:
        await client.initialize()
        result = await client.call_tool("remember", dict(
            topic="阅读", subject="self", source_id="book-1", text="想读自然随笔", occurred_on="2026-12-01"))
        assert not result.isError
    async with stdio_client(reader) as streams, ClientSession(*streams) as client:
        await client.initialize()
        assert "remember" not in {tool.name for tool in (await client.list_tools()).tools}
        result = await client.call_tool("recall", {"query": "阅读"})
        assert not result.isError and "自然随笔" in result.content[0].text

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="拾忆 试用 ") as tmp:
        root = Path(tmp).resolve()
        with ZipFile(sys.argv[1]) as archive:
            assert not any(name.endswith((".db", ".sqlite3", ".env", "clients.json")) for name in archive.namelist())
            assert "PersonalMemory/开始试用.txt" in archive.namelist()
            archive.extractall(root)
        if len(sys.argv) > 2:
            model = root / "PersonalMemory" / "models" / "e5-small"
            model.mkdir(parents=True)
            for name in ("model.onnx", "tokenizer.json"):
                shutil.copyfile(Path(sys.argv[2]) / name, model / name)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:
                params = exercise(browser.new_page(), root / "PersonalMemory", root / "本地试用.sqlite3")
            finally:
                browser.close()
        asyncio.run(asyncio.wait_for(independent_clients(*params), timeout=30))
    print("OK: extracted app, UI, JSON/TOML, MCP write, edit, recall, revoke, delete, clean exit, independent clients with UI closed")
