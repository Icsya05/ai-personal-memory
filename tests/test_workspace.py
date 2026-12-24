from datetime import date
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError

from personal_memory.client import Client

NOTE = dict(topic="陶艺", subject="self", text="我在练习拉坯。", occurred_on="2026-05-10", kind="skill")


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        from personal_memory.workspace import serve
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.server = serve(Path(tmp.name) / "memory.sqlite3")
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        base, key = self.server.link.split("#")
        self.ui = Client(base, key)

    def connect(self, role="writer", scope="selected"):
        return self.ui.request("POST", "/connections", {"name": "画室" + scope, "role": role, "scope": scope})

    def test_session_required_and_stale_edits_rejected(self):
        with self.assertRaises(HTTPError) as err:
            Client(self.ui.url, "bogus").request("GET", "/state")
        self.assertEqual(401, err.exception.code)
        note = self.ui.request("POST", "/memories", NOTE)
        path = "/memories/" + note["id"]
        self.ui.request("PATCH", path, {"version": 1, "text": "我已经独立拉坯。"})
        with self.assertRaises(HTTPError) as err:
            self.ui.request("DELETE", path, {"version": 1})
        self.assertEqual(409, err.exception.code)
        self.assertEqual("我已经独立拉坯。", self.ui.request("GET", "/state")["memories"][0]["text"])
        self.ui.request("DELETE", path, {"version": 2})
        self.assertFalse(self.ui.request("GET", "/state")["memories"])

    def test_hybrid_reads_new_edits_and_respects_sharing(self):
        import struct
        from personal_memory.workspace import Library, OWNER

        class Embedding:
            database_id = "workshop"
            def embed_passage(self, text):
                return struct.pack("<2f", 1, 0) if "拉坯" in text else struct.pack("<2f", 0, 1)
            def embed_query(self, text):
                return struct.pack("<2f", 1, 0)

        note = self.ui.request("POST", "/memories", NOTE)
        config = self.connect("reader")
        store = Library(Path(self.ui.request("GET", "/state")["path"]))
        reader = store.authorize(config["config"]["env"]["MEMORY_TOKEN"])
        data = {"query": "泥土成型"}
        self.assertEqual("keyword", store.recall(OWNER, data)["strategy"])
        store.vectorizer = Embedding()
        self.assertEqual("hybrid", store.recall(OWNER, data)["strategy"])
        self.assertEqual([], store.recall(reader, data)["evidence"])
        self.assertEqual(note["id"], store.recall(OWNER, data)["evidence"][0]["id"])
        self.ui.request("PATCH", "/memories/" + note["id"], {"version": 1, "readers": [config["id"]]})
        self.assertEqual(note["id"], store.recall(reader, data)["evidence"][0]["id"])
        self.ui.request("PATCH", "/memories/" + note["id"], {"version": 2, "text": "只练上釉"})
        self.assertEqual([], store.recall(reader, data)["evidence"])
        self.ui.request("PATCH", "/memories/" + note["id"], {"version": 3, "text": "拉坯"})
        self.assertEqual(note["id"], store.recall(reader, data)["evidence"][0]["id"])
        self.ui.request("PATCH", "/memories/" + note["id"], {"version": 4, "subject": "other"})
        self.assertEqual([], store.recall(OWNER, data)["evidence"])

    def test_upgrade_keeps_old_permissions_and_memories(self):
        from personal_memory.workspace import Library
        note = self.ui.request("POST", "/memories", NOTE)
        connection = self.connect("reader")
        db = Path(self.ui.request("GET", "/state")["path"])
        with sqlite3.connect(str(db)) as conn:
            conn.executescript("""
                ALTER TABLE workspace_grants RENAME TO old_grants;
                CREATE TABLE workspace_grants AS
                    SELECT id, name, role, scope, digest, active FROM old_grants;
                DROP TABLE old_grants;
            """)
        conn.close()
        upgraded = Library(db)
        token = connection["config"]["env"]["MEMORY_TOKEN"]
        self.assertEqual("reader", upgraded.authorize(token)["role"])
        self.assertIsNone(upgraded.grants()[0]["last_used_at"])
        self.assertEqual(note, self.ui.request("GET", "/state")["memories"][0])

    def test_no_owner_connections_or_leaked_tokens(self):
        with self.assertRaises(HTTPError):
            self.connect("owner")
        config = self.connect()["config"]
        self.assertNotIn(config["env"]["MEMORY_TOKEN"], json.dumps(self.ui.request("GET", "/state")))


@unittest.skipIf(sys.version_info < (3, 10) or not importlib.util.find_spec("mcp"), "MCP SDK requires Python 3.10+")
class BridgeTest(unittest.TestCase):
    setUp = WorkspaceTest.setUp
    connect = WorkspaceTest.connect

    def test_two_task_conversations_and_revoked_access(self):
        connection=self.connect()
        rpc=self.bridge(connection)
        def call(name,**args):
            res=rpc("tools/call",name=name,arguments=args)
            self.assertFalse(res["isError"],res)
            return json.loads(res["content"][0]["text"])
        self.assertEqual([],call("task_open")["tasks"])
        def start(title):
            t=self.ui.request("POST","/projects",dict(title=title,goal="目标",readers=[connection["id"]]))
            return call("task_open",task_id=t["id"])["run_id"]
        a,b=start("分析"),start("摄影")
        saved=call("task_add",run_id=a,kind="material",source_id="handbook",source="测试讲义",
             occurred_on="2025-01-01",title="讲义",body="求导之前检查定义域")
        tasks={t["title"]:t["id"] for t in call("task_open")["tasks"]}
        args=dict(entry_id=saved["id"],entry_version=1,part="1.1")
        focused=call("task_open",task_id=tasks["分析"],**args)
        self.assertEqual(focused["focus"]["id"],saved["id"])
        self.assertNotEqual(focused["run_id"],a)
        self.assertTrue(rpc("tools/call",name="task_open",arguments=dict(task_id=tasks["摄影"],**args))["isError"])
        self.assertFalse(call("task_recall",run_id=b,query="定义域")["materials"])
        self.assertIn("求导之前",str(call("task_recall",run_id=a,query="定义域")))
        self.assertFalse(call("recall",query="定义域")["evidence"])
        call("task_add",run_id=a,kind="attempt",source_id="trial",occurred_on="2026-01-01",
             title="方程",body="用换元法处理",method="换元法",knowledge="函数",ability="降次")
        self.assertEqual(call("task_labels",run_id=a,field="method",knowledge="函数")["labels"],["换元法"])
        self.assertEqual(call("task_labels",run_id=b,field="method")["labels"],[])
        self.assertFalse(call("task_recall",run_id=a,query="函数",practice_method="求导")["attempts"])
        self.assertEqual(1,len(call("task_recall",run_id=a,query="函数",practice_method="换元法",
                                   ability="降次")["attempts"]))
        concise=call("task_recall",run_id=a,query="函数",purpose="explain",stuck=False)
        self.assertEqual(concise["attempts"][0]["stage"],"过程记录")
        self.assertLessEqual(len(json.dumps(concise,ensure_ascii=False,separators=(",",":"))),1200)
        case=dict(run_id=a,kind="attempt",source_id="second",occurred_on="2026-01-02",
                  title="练习",body="教练让我从反面想，我照做以后完成了证明。",stage="独立完成")
        refusal=call("task_add",**case)
        self.assertEqual(refusal["status"],"review_stage")
        self.assertFalse(refusal["created"])
        self.assertNotIn(case["body"],str(refusal))
        self.assertFalse(call("task_recall",run_id=a,query="反面")["attempts"])
        prev=call("task_add",run_id=a,kind="attempt",source_id="foundation",title="基础练习",
                  occurred_on=str(date.today()),body="收到提示后才做对",knowledge="阶乘",
                  stage="提示后完成",gap="分母漏掉因子")
        self.assertTrue(prev["created"])
        ref=call("task_recall",run_id=a,query="泰勒公式",purpose="explain")["prerequisites"]
        self.assertEqual(ref[0]["id"],prev["id"])
        self.assertNotIn("prerequisites",call("task_recall",run_id=b,query="泰勒公式",purpose="explain"))
        self.assertNotIn("prerequisites",call("task_recall",run_id=a,query="泰勒公式",purpose="explain",prerequisites=[]))
        self.assertIn("分母漏掉因子",str(call("task_recall",run_id=a,query="排列问题",purpose="explain",prerequisites=["阶乘"])))
        retry=call("task_add",**dict(case,stage="提示后完成"))
        self.assertTrue(retry["created"])
        self.assertFalse(call("task_add",**dict(case,stage="提示后完成"))["created"])
        denied=rpc("tools/call",name="task_add",arguments=dict(case,source_id="stop",body="请不要记下来"))
        self.assertTrue(denied["isError"])
        self.assertNotIn("review_stage",str(denied))
        self.ui.request("DELETE","/connections/"+connection["id"])
        self.assertTrue(rpc("tools/call",name="task_recall",arguments=dict(run_id=a,query="定义域"))["isError"])
        self.assertTrue(rpc("tools/call",name="task_labels",arguments=dict(run_id=a,field="method"))["isError"])

    def bridge(self, connection):
        config = connection["config"]
        process = subprocess.Popen([config["command"], *config["args"]], env={**os.environ, **config["env"]},
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        def close():
            process.stdin.close()
            process.wait(timeout=12)
            process.stdout.close()
        self.addCleanup(close)
        def rpc(method, **params):
            data = dict(jsonrpc="2.0", method=method, params=params)
            if not method.startswith("notifications/"):
                data["id"] = 1
            process.stdin.write((json.dumps(data) + "\n").encode())
            process.stdin.flush()
            if "id" in data:
                line = process.stdout.readline()
                self.assertTrue(line, "MCP process exited")
                return json.loads(line)["result"]
        rpc("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "test", "version": "1"})
        rpc("notifications/initialized")
        return rpc

    def test_ai_write_owner_edit_ai_recall_and_live_revocation(self):
        connection = self.connect()
        rpc = self.bridge(connection)
        self.assertIn("remember", [t["name"] for t in rpc("tools/list")["tools"]])
        saved = rpc("tools/call", name="remember", arguments=dict(NOTE, source_id="lesson-1"))
        self.assertFalse(saved["isError"], saved)
        note, = self.ui.request("GET", "/state")["memories"]
        self.assertEqual(NOTE["text"], note["text"])
        self.ui.request("PATCH", "/memories/" + note["id"], {"version": 1, "text": "我可以独立拉坯了。"})
        def recall():
            return rpc("tools/call", name="recall", arguments={"query": "陶艺"})
        self.assertIn("独立拉坯", str(recall()))
        self.ui.request("DELETE", "/connections/" + connection["id"])
        self.assertTrue(recall()["isError"])
        self.assertNotIn("独立拉坯", str(recall()))

    def test_tool_status_only_tracks_success_without_query_or_content(self):
        connection = self.connect()
        rpc = self.bridge(connection)

        def status():
            return self.ui.request("GET", "/state")["connections"][0]

        self.assertIsNone(status()["last_used_at"])
        self.assertTrue(rpc("tools/call", name="recall", arguments={"query": ""})["isError"])
        self.assertIsNone(status()["last_used_at"])
        self.assertFalse(rpc("tools/call", name="remember", arguments=dict(NOTE, source_id="a"))["isError"])
        self.assertEqual("remember", status()["last_tool"])
        self.assertNotIn(NOTE["text"], str(status()))
        before = self.ui.request("GET", "/ping")
        self.assertFalse(rpc("tools/call", name="recall", arguments={"query": "秘密关键词"})["isError"])
        self.assertEqual("recall", status()["last_tool"])
        self.assertNotIn("秘密关键词", str(status()))
        self.assertNotEqual(before, self.ui.request("GET", "/ping"))
        self.assertFalse(rpc("tools/call", name="check_evidence",
                             arguments={"topic": "陶艺", "required_kinds": ["skill"]})["isError"])
        self.assertEqual("check_evidence", status()["last_tool"])
        self.assertTrue(status()["last_used_at"])
        self.ui.request("DELETE", "/connections/" + connection["id"])
        previous = status()
        self.assertTrue(rpc("tools/call", name="recall", arguments={"query": "陶艺"})["isError"])
        self.assertEqual(previous, status())

    def test_reader_scope_sharing_and_no_write(self):
        note = self.ui.request("POST", "/memories", NOTE)
        connection = self.connect("reader")
        rpc = self.bridge(connection)
        self.assertNotIn("remember", [t["name"] for t in rpc("tools/list")["tools"]])
        self.assertTrue(rpc("tools/call", name="remember", arguments=dict(NOTE, source_id="x"))["isError"])
        def check(client):
            return client("tools/call", name="check_evidence",
                          arguments=dict(topic="陶艺", required_kinds=["skill"]))
        self.assertNotIn("练习拉坯", str(check(rpc)))
        self.ui.request("PATCH", "/memories/" + note["id"], {"version": 1, "readers": [connection["id"]]})
        self.assertIn("练习拉坯", str(check(rpc)))
        self.ui.request("PATCH", "/memories/" + note["id"], {"version": 2, "readers": []})
        self.assertNotIn("练习拉坯", str(check(rpc)))
        all_self = self.bridge(self.connect("reader", "all_self"))
        self.assertIn("练习拉坯", str(check(all_self)))
        self.ui.request("PATCH", "/memories/" + note["id"], {"version": 3, "subject": "other"})
        self.assertNotIn("练习拉坯", str(check(all_self)))
