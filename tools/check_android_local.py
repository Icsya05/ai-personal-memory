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
import sys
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
        saved = run("save", topic=TOPIC, text=text, kind="experience", share=share, **dates)
        assert saved["created"]
    item = run("save", topic=TOPIC, text="分桶验收已删除证据", kind="experience", share=True)
    deleted = run("delete", id=item["id"], version=1)
    assert deleted["id"] == item["id"]


def tasks(run):
    task = dict(id=TASK, title="分桶验收本地任务", goal="把计数步骤写清楚", status="active")
    task["label_rules"] = "private local labels"
    entry = dict(id=ENTRY, task_id=TASK, kind="attempt", title="第一题", body="分桶验收任务证据")
    original = run("cloudTasks")
    added = run("taskSave", stamp=original["stamp"], item=task)
    assert added["ok"]
    stale = run("taskSave", stamp=original["stamp"], item=entry)
    assert stale == {"ok": False}
    added_entry = run("taskSave", stamp=added["stamp"], item=entry)
    assert added_entry["ok"]
    repeated = run("taskSave", stamp=added_entry["stamp"], item=entry)
    assert repeated["ok"]
    assert run("cloudTasks")["rows"] == [task, entry]
    row=dict(id="b"*32,task_id=TASK,kind="milestone",title="Owner stage",body="Plan only",
             occurred_on=str(date.today()),milestone_state="done",updated_at="2026-12-30T08:00:00Z")
    current=run("cloudTasks")
    assert "error" in run("taskSave",stamp=current["stamp"],item=row)
    row["body"]+="\n\n【完成依据】\nVerified one sample"
    ack=run("taskSave",stamp=current["stamp"],item=row)
    assert ack["ok"]
    assert run("taskRemove",stamp=ack["stamp"],id=row["id"])["ok"]



async def exercise(classpath, directory):
    query = {"query": TOPIC}
    args = dict(topic=TOPIC, text="分桶验收重复写证据", source_id="fixture-one",
                occurred_on=str(date.today()), kind="exercise", subject="self", stage="提示后完成")
    denied = {"jsonrpc": "2.0", "id": 20, "method": "tools/list", "params": {}}

    with engine(classpath, directory) as run:
        unpaired = run("start", desktop=True, write=True)
        assert "error" in unpaired
        seed(run)
        tasks(run)
        reader = run("start", desktop=False, write=False)
        with httpx.Client(trust_env=False, timeout=5) as http:
            response = http.post(endpoint(reader), json=denied)
            assert response.status_code == 401
            for method in ("GET", "POST"):
                for auth in ({}, authorization(reader)):
                    response = http.request(method, endpoint(reader), json=denied if method == "POST" else None,
                                            headers={**auth, "Origin": "https://fixture.invalid"})
                    assert response.status_code == 403, (method, response.status_code)
            response = http.get(endpoint(reader), headers=authorization(reader))
            assert response.status_code == 405
            assert response.headers.get("allow") == "POST"
        async with mcp_session(reader) as session:
            listed = await session.list_tools()
            assert {tool.name for tool in listed.tools} == {"recall"}
            hits = (await call(session, "recall", query))["evidence"]
            assert [row["text"] for row in hits] == ["分桶验收共享证据"]
            before = (directory / "notes.json").read_bytes()
            await call(session, "remember", args, error=True)
            assert (directory / "notes.json").read_bytes() == before

        writer = run("start", desktop=False, write=True)
        assert writer["token"] != reader["token"]
        with httpx.Client(trust_env=False, timeout=5) as http:
            response = http.post(endpoint(writer), json=denied, headers=authorization(reader))
            assert response.status_code == 401
        async with mcp_session(writer) as session:
            listed = await session.list_tools()
            assert {tool.name for tool in listed.tools} == {"recall", "remember"}
            before = (directory / "notes.json").read_bytes()
            await call(session, "remember", {**args, "subject": "other"}, error=True)
            assert (directory / "notes.json").read_bytes() == before
            created = await call(session, "remember", args)
            assert created["created"] is True
            before = (directory / "notes.json").read_bytes()
            repeated = await call(session, "remember", args)
            assert repeated == {"created": False, "id": created["id"]}
            assert (directory / "notes.json").read_bytes() == before
            await call(session, "remember", {**args, "text": "分桶验收冲突写入"}, error=True)
            await call(session, "task_open", {}, error=True)
            assert (directory / "notes.json").read_bytes() == before

        async with mcp_session(writer) as session:
            hits = (await call(session, "recall", query))["evidence"]
            assert {row["id"] for row in hits if "重复写证据" in row["text"]} == {created["id"]}
            assert len(hits) == 2 and all("分桶验收任务证据" not in row["text"] for row in hits)
        # Structured tasks must be explicitly included in a local MCP session.
        task_reader = run("start", desktop=False, write=False, tasks=True)
        async with mcp_session(task_reader) as session:
            listed = await session.list_tools()
            assert {t.name for t in listed.tools} == {"recall", "task_open", "task_milestones", "task_recall"}
            headers=(await call(session, "task_open", {}))["tasks"]
            assert len(headers) == 1 and "label_rules" not in headers[0]
            await call(session, "task_create", {}, error=True)
        task_writer = run("start", desktop=False, write=True, tasks=True)
        plan = dict(request_id="10000000-0000-4000-8000-000000000001", title="Synthetic new course",
                    goal="Practice ceramics", occurred_on=str(date.today()),
                    milestones=[dict(title="Stage 1", body="One trial", milestone_state="active"),
                                dict(title="Stage 2", body="Review", milestone_state="planned")])
        async with mcp_session(task_writer) as session:
            listed = await session.list_tools()
            assert {t.name for t in listed.tools} == {"recall", "remember", "task_open", "task_milestones", "task_recall",
                "task_create", "task_update", "task_add_progress", "task_set_milestone", "task_link"}
            before_notes = (directory / "notes.json").read_bytes()
            await call(session, "task_create", {**plan, "milestones":[dict(title="Not done",body="None",milestone_state="done")]}, error=True)
            await call(session,"task_create",{**plan,"goal":"password: synthetic-secret"},error=True)
            assert len(run("cloudTasks")["rows"]) == 2
            created_task = await call(session, "task_create", plan)
            task_id = created_task["task_id"]
            assert created_task["created"] is True
            assert (await call(session, "task_create", plan))["created"] is False
            await call(session, "task_create", {**plan,"goal":"Different goal"}, error=True)
            opened = await call(session, "task_open", {"task_id":task_id})
            assert opened["task"]["goal"] == plan["goal"]
            milestones = await call(session,"task_milestones",{"task_id":task_id})
            assert len(milestones["entries"]) == 2
            first = next(x for x in milestones["entries"] if x["title"] == "Stage 1")
            await call(session,"task_set_milestone",{"task_id":task_id,"entry_id":first["id"],"expected_stamp":milestones["stamp"],"milestone_state":"done"},error=True)
            completion = await call(session,"task_set_milestone",{"task_id":task_id,"entry_id":first["id"],"expected_stamp":milestones["stamp"],"milestone_state":"done","evidence":"One verified trial"})
            await call(session,"task_update",{"task_id":task_id,"expected_stamp":milestones["stamp"],"goal":"Stale"},error=True)
            await call(session,"task_update",{"task_id":task_id,"expected_stamp":completion["stamp"],"goal":"Practice and review"})
            progress = dict(task_id=task_id,request_id="10000000-0000-4000-8000-000000000002",title="Trial",body="Observed actual result",occurred_on=str(date.today()))
            recorded = await call(session,"task_add_progress",progress)
            assert recorded["created"] and not (await call(session,"task_add_progress",progress))["created"]
            await call(session,"task_add_progress",{**progress,"body":"Conflicting text"},error=True)
            assert (directory / "notes.json").read_bytes() == before_notes
            opened = await call(session,"task_open",{"task_id":task_id})
            assert opened["task"]["goal"] == "Practice and review"
            assert any(x.get("milestone_state") == "done" and "One verified trial" in x["body"] for x in opened["entries"])
            assert len(opened["entries"]) == 3
        revoked = run("start", desktop=False, write=True)
        async with mcp_session(revoked) as session:
            await call(session,"task_open",{},error=True)
        credential=run("save",topic=TOPIC,text="password: synthetic-secret",kind="experience",share=False)
        full=run("start",desktop=False,write=False,all_self=True)
        async with mcp_session(full) as session:
            hits=(await call(session,"recall",query))["evidence"]
            assert len(hits)==3 and all("synthetic-secret" not in x["text"] for x in hits)
        ref_reader=run("start",desktop=False,write=False,references=True)
        async with mcp_session(ref_reader) as session:
            assert {t.name for t in (await session.list_tools()).tools}=={"recall","reference_search","reference_read"}
            assert (await call(session,"reference_search",{}))["results"]==[]
        ref_writer=run("start",desktop=False,write=True,references=True)
        ref_plan=dict(request_id="20000000-0000-4000-8000-000000000001",topic="Synthetic reference",text="Summary",
                      body="Reference 🧠 "+("Full source. "*700),occurred_on=str(date.today()))
        async with mcp_session(ref_writer) as session:
            created_ref=await call(session,"reference_create",ref_plan);assert created_ref["created"]
            assert not (await call(session,"reference_create",ref_plan))["created"]
            await call(session,"reference_create",{**ref_plan,"body":"Conflict"},error=True)
            doc=created_ref["document_id"];meta=(await call(session,"reference_search",{"query":"Synthetic"}))["results"][0]
            assert meta["subject"]=="reference"
            offset=0;parts=[]
            while offset is not None:
                page=await call(session,"reference_read",{"document_id":doc,"offset":offset,"expected_version":meta["version"]})
                parts.append(page["text"]);offset=page["next_offset"]
            assert "".join(parts)==ref_plan["body"]
            changed=await call(session,"reference_update",{"document_id":doc,"expected_version":meta["version"],"body":"Corrected"})
            await call(session,"reference_update",{"document_id":doc,"expected_version":meta["version"],"body":"Stale"},error=True)
            await call(session,"reference_remove",{"document_id":doc,"expected_version":changed["version"]})
            assert (await call(session,"reference_search",{"query":""}))["results"]==[]
        stopped = run("stop")
        assert stopped == {"ok": True}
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
            response = http.post(endpoint(again), json=denied, headers=authorization(writer))
            assert response.status_code == 401
        async with mcp_session(again) as session:
            before = (directory / "notes.json").read_bytes()
            repeated = await call(session, "remember", args)
            assert repeated == {"created": False, "id": created["id"]}
            assert (directory / "notes.json").read_bytes() == before
            hits = (await call(session, "recall", query))["evidence"]
            assert {row["id"] for row in hits if "重复写证据" in row["text"]} == {created["id"]}
        resumed=run("start",desktop=False,write=True,tasks=True)
        async with mcp_session(resumed) as session:
            retry=await call(session,"task_create",plan)
            assert not retry["created"] and retry["task_id"] == task_id
            assert len((await call(session,"task_open",{"task_id":task_id}))["entries"]) == 3
            await call(session,"task_add_progress",{**progress,"body":"Conflicting text"},error=True)
            assert not (await call(session,"task_add_progress",progress))["created"]
            state=run("cloudTasks")
            assert run("taskRemove",stamp=state["stamp"],id=task_id)["ok"]
            await call(session,"task_create",plan,error=True)
        removed = run("taskRemove", id=TASK, stamp=run("cloudTasks")["stamp"])
        assert removed["ok"]
        assert run("cloudTasks")["rows"] == []


def main():
    if not __debug__:
        sys.exit("Android acceptance must run without Python -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("json_jar", type=lambda value: Path(value).resolve(strict=True))
    parser.add_argument("--http-classpath", default="", help="Classpath of pinned Android HTTP dependency jars")
    args = parser.parse_args()
    dependencies = os.pathsep.join(filter(None, (str(args.json_jar), args.http_classpath)))
    with TemporaryDirectory(prefix="shiyi-local-mcp-") as name:
        directory = Path(name)
        classes = directory / "classes"
        classes.mkdir()
        subprocess.run(["javac", "-encoding", "UTF-8", "-cp", dependencies,
                        "-d", str(classes), str(ANDROID / "SyncProbe.java"), str(ANDROID / "Smoke.java"),
                        *(str(SOURCE / path) for path in ("Engine.java", "Archive.java", "TaskStore.java","ReferenceStore.java",
                                                           "TaskMaterialFolders.java","MaterialFiles.java","MemoryRetention.java"))],
                       cwd=ROOT, check=True)
        classpath = str(classes) + os.pathsep + dependencies
        smoke = directory / "smoke"
        smoke.mkdir()
        subprocess.run(["java", "-ea", "-cp", classpath, "app.shiyi.memory.Smoke", str(smoke)],
                       cwd=ROOT, check=True, timeout=45)
        asyncio.run(asyncio.wait_for(exercise(classpath, directory), timeout=30))
    print(f"PASS MCP SDK {version('mcp')}: initialize, tools/list, recall, remember, independently authorized structured task tools")
    print("PASS bearer gate, local scope, write permissions, revocation, restart, duplicate/conflict")
    print("PASS TaskStore local stamp checks, replay, restart, cascade removal")


if __name__ == "__main__":
    main()
