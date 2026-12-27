"""Run the Android Engine's loopback MCP server on a fresh JVM scratch library."""
import argparse
import asyncio
from contextlib import asynccontextmanager, contextmanager
from datetime import date, timedelta
from importlib.metadata import version
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android"
SOURCE = ANDROID / "src/app/shiyi/memory"
TOPIC = "分桶验收"
TASK = "T123456789ABC"
ENTRY = "a" * 32


@contextmanager
def engine(classpath, directory):
    command = ["java", "-cp", classpath, "app.shiyi.memory.SyncProbe",
               str(directory / "notes.json"), str(directory / "tasks.json")]
    with subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8") as proc:
        def run(op, **args):
            proc.stdin.write(json.dumps(dict(op=op, args=args), ensure_ascii=False) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            assert line, "Android Engine fixture exited unexpectedly"
            return json.loads(line)

        try:
            yield run
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
                raise
            assert proc.returncode == 0


def endpoint(grant):
    return f"http://127.0.0.1:{grant['port']}/mcp"


def authorization(grant):
    return {"Authorization": "Bearer " + grant["token"]}


@asynccontextmanager
async def mcp_session(grant):
    async with httpx.AsyncClient(headers=authorization(grant), trust_env=False, timeout=5) as http:
        async with streamable_http_client(endpoint(grant), http_client=http) as (reader, writer, session_id):
            async with ClientSession(reader, writer) as session:
                init = await session.initialize()
                assert init.serverInfo.name == "shiyi"
                assert init.protocolVersion in {"2025-03-26", "2025-06-18", "2025-11-25"}
                assert session_id() is None
                yield session


async def call(session, name, args, *, error=False):
    result = await session.call_tool(name, args)
    assert result.isError == error
    assert len(result.content) == 1 and result.content[0].type == "text"
    return json.loads(result.content[0].text)


def seed(run):
    current = str(date.today())
    old = str(date.today() - timedelta(days=30))
    for text, share, dates in (
        ("分桶验收共享证据", True, {"occurred_on": current}),
        ("分桶验收仅本机证据", False, {"occurred_on": current}),
        ("分桶验收已过期证据", True, {"occurred_on": old, "valid_until": old}),
    ):
        assert run("save", topic=TOPIC, text=text, kind="experience", share=share, **dates)["created"]
    item = run("save", topic=TOPIC, text="分桶验收已删除证据", kind="experience", share=True)
    assert run("delete", id=item["id"], version=1)["id"] == item["id"]


def tasks(run):
    task = dict(id=TASK, title="分桶验收本地任务", goal="把计数步骤写清楚", status="active")
    entry = dict(id=ENTRY, task_id=TASK, kind="attempt", title="第一题", body="分桶验收任务证据")
    original = run("cloudTasks")
    added = run("taskSave", stamp=original["stamp"], item=task)
    assert added["ok"]
    assert run("taskSave", stamp=original["stamp"], item=entry) == {"ok": False}
    added_entry = run("taskSave", stamp=added["stamp"], item=entry)
    assert added_entry["ok"]
    assert run("taskSave", stamp=added_entry["stamp"], item=entry)["ok"]
    assert run("cloudTasks")["rows"] == [task, entry]


async def exercise(classpath, directory):
    query = {"query": TOPIC}
    args = dict(topic=TOPIC, text="分桶验收重复写证据", source_id="fixture-one",
                occurred_on=str(date.today()), kind="exercise", subject="self", stage="提示后完成")
    denied = {"jsonrpc": "2.0", "id": 20, "method": "tools/list", "params": {}}

    with engine(classpath, directory) as run:
        assert "error" in run("start", desktop=True, write=True)
        seed(run)
        tasks(run)
        reader = run("start", desktop=False, write=False)
        with httpx.Client(trust_env=False, timeout=5) as http:
            assert (http.post(endpoint(reader), json=denied)).status_code == 401
            assert (http.post(endpoint(reader), json=denied,
                                    headers={**authorization(reader), "Origin": "https://fixture.invalid"})).status_code == 401
            response = http.get(endpoint(reader), headers=authorization(reader))
            assert response.status_code == 405
            assert response.headers.get("allow") == "POST"
        async with mcp_session(reader) as session:
            assert {tool.name for tool in (await session.list_tools()).tools} == {"recall"}
            hits = (await call(session, "recall", query))["evidence"]
            assert [row["text"] for row in hits] == ["分桶验收共享证据"]
            await call(session, "remember", args, error=True)

        writer = run("start", desktop=False, write=True)
        assert writer["token"] != reader["token"]
        with httpx.Client(trust_env=False, timeout=5) as http:
            assert (http.post(endpoint(writer), json=denied, headers=authorization(reader))).status_code == 401
        async with mcp_session(writer) as session:
            assert {tool.name for tool in (await session.list_tools()).tools} == {"recall", "remember"}
            await call(session, "remember", {**args, "subject": "other"}, error=True)
            created = await call(session, "remember", args)
            assert created["created"] is True
            assert await call(session, "remember", args) == {"created": False, "id": created["id"]}
            await call(session, "remember", {**args, "text": "分桶验收冲突写入"}, error=True)
            await call(session, "task_open", {}, error=True)

        async with mcp_session(writer) as session:
            hits = (await call(session, "recall", query))["evidence"]
            assert {row["id"] for row in hits if "重复写证据" in row["text"]} == {created["id"]}
            assert len(hits) == 2 and all("分桶验收任务证据" not in row["text"] for row in hits)
        assert run("stop") == {"ok": True}
        with httpx.Client(trust_env=False, timeout=5) as http:
            try:
                http.post(endpoint(writer), json=denied, headers=authorization(writer))
            except httpx.ConnectError:
                pass
            else:
                raise AssertionError("revoked listener was still reachable")
        stored = run("cloudTasks")

    with engine(classpath, directory) as run:
        assert run("cloudTasks") == stored
        again = run("start", desktop=False, write=True)
        assert again["token"] not in {reader["token"], writer["token"]}
        with httpx.Client(trust_env=False, timeout=5) as http:
            assert (http.post(endpoint(again), json=denied, headers=authorization(writer))).status_code == 401
        async with mcp_session(again) as session:
            assert await call(session, "remember", args) == {"created": False, "id": created["id"]}
            hits = (await call(session, "recall", query))["evidence"]
            assert {row["id"] for row in hits if "重复写证据" in row["text"]} == {created["id"]}
        assert run("taskRemove", id=TASK, stamp=stored["stamp"])["ok"]
        assert run("cloudTasks")["rows"] == []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("json_jar", type=lambda value: Path(value).resolve(strict=True))
    args = parser.parse_args()
    with TemporaryDirectory(prefix="shiyi-local-mcp-") as name:
        directory = Path(name)
        classes = directory / "classes"
        classes.mkdir()
        subprocess.run(["javac", "-encoding", "UTF-8", "-cp", str(args.json_jar),
                        "-d", str(classes), str(ANDROID / "SyncProbe.java"), str(ANDROID / "Smoke.java"),
                        *(str(SOURCE / path) for path in ("Engine.java", "Archive.java", "TaskStore.java"))],
                       cwd=ROOT, check=True)
        classpath = str(classes) + os.pathsep + str(args.json_jar)
        smoke = directory / "smoke"
        smoke.mkdir()
        subprocess.run(["java", "-ea", "-cp", classpath, "app.shiyi.memory.Smoke", str(smoke)],
                       cwd=ROOT, check=True, timeout=45)
        asyncio.run(asyncio.wait_for(exercise(classpath, directory), timeout=30))
    print(f"PASS MCP SDK {version('mcp')}: initialize, tools/list, recall, remember, no task tools")
    print("PASS bearer gate, local scope, write permissions, revocation, restart, duplicate/conflict")
    print("PASS TaskStore local stamp checks, replay, restart, cascade removal")


if __name__ == "__main__":
    main()
