import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from personal_memory.catalog import import_catalog
from personal_memory.store import Problem
from personal_memory.workspace import Library, OWNER

PASSWORD = "测试口令 tea & travel"
NOTE = dict(topic="饮品", text="我喜欢红茶", subject="self", kind="preference", occurred_on="2025-03-01")


class Backups(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.src = Library(self.folder/"one.db")
        self.dest = Library(self.folder/"two.db")

    def export(self):
        data = self.src.dispatch("POST", "/backup/export", {"password":PASSWORD})
        return dict(file=data["file"], password=PASSWORD)

    def test_portable_history_permissions_and_originals(self):
        grant = self.src.grant(dict(name="仅此设备",role="writer",scope="selected"))
        token = grant["config"]["env"]["MEMORY_TOKEN"]
        first = self.src.dispatch("POST","/memories",dict(NOTE,readers=[grant["id"]]))
        self.src.edit_alias(OWNER,first["topic_id"],dict(name="茶饮"))
        self.src.dispatch("POST","/memories",dict(NOTE,text="我不喜欢红茶了"))
        import_catalog(self.src,[dict(group="notes",properties={"url":"https://app.notion.com/p/"+"a"*32,
            "条目":"私有资料","createdTime":"2025-03-01"},body="原始笔记")])
        data=self.export()
        self.assertNotIn("原始笔记".encode(),base64.b64decode(data["file"]))
        from personal_memory.backup import unlock
        clear=unlock(base64.b64decode(data["file"]),PASSWORD)
        self.assertNotIn(token.encode(),clear)
        self.assertNotIn(b"workspace_grants",clear)
        self.assertNotIn(b"memory_vectors",clear)
        preview=self.dest.dispatch("POST","/backup/preview",data)
        self.assertEqual((3,1), (preview["count"],preview["documents"]))
        self.assertEqual([],self.dest.list(OWNER))
        self.dest.dispatch("POST","/backup/restore",dict(data,confirm=preview["confirm"]))
        self.assertFalse(self.dest.grants())
        self.assertTrue(self.dest.get(first["id"],OWNER)["superseded"])
        self.assertFalse(self.dest.get(first["id"],OWNER)["readers"])
        self.assertIn("原始笔记",str(self.dest.dispatch("GET","/state",{})["documents"]))
        self.assertEqual(["我不喜欢红茶了"],[r["text"] for r in self.dest.recall(OWNER,dict(query="茶饮"))["evidence"]])
        self.assertFalse(self.dest.recall(OWNER,dict(query="私有资料"))["evidence"])

    def test_recovery_commit_moves_provenance_atomically(self):
        from personal_memory import cloud
        old = "a"*32
        new = "b"*32
        with self.src.connection(write=True) as db:
            cloud.apply(self.src, db, dict(NOTE, id=old))
            db.execute("INSERT INTO notion_documents VALUES(?,?,?,?)",(old,"practice","{}","私有附件"))
        data = self.export()
        preview = self.dest.dispatch("POST","/backup/preview",data)
        self.dest.dispatch("POST","/backup/restore",dict(data,confirm=preview["confirm"]))
        changes = [dict(id=old, deleted=True),dict(NOTE,id=new,recoveredFrom=old)]
        with self.assertRaises(Problem), self.dest.connection(write=True) as db:
            cloud.commit_changes(self.dest,db,changes+[dict(id="bad")])
        with self.dest.connection(write=True) as db:
            self.assertTrue(cloud.read(db)["records"][0]["restoring"])
            cloud.commit_changes(self.dest,db,changes)
            self.assertEqual(new,db.execute("SELECT memory_id FROM notion_documents").fetchone()[0])
            self.assertFalse(any("restoring" in r for r in cloud.read(db)["records"]))
        self.assertEqual([new],[r["id"] for r in self.dest.recall(OWNER,dict(query="饮品"))["evidence"]])

    def test_password_damage_and_stale_preview_are_safe(self):
        self.src.dispatch("POST","/memories",NOTE)
        data=self.export()
        for bad in [dict(data,password="another secret"),dict(data,file=data["file"][:-12]),dict(file="!",password=PASSWORD)]:
            with self.assertRaises(Problem):
                self.dest.dispatch("POST","/backup/preview",bad)
        with self.assertRaises(Problem):
            self.dest.dispatch("POST","/backup/restore",data)
        pending=self.dest.dispatch("POST","/backup/preview",data)
        self.dest.dispatch("POST","/memories",dict(NOTE,text="我喜欢咖啡"))
        with self.assertRaises(Problem):
            self.dest.dispatch("POST","/backup/restore",dict(data,confirm=pending["confirm"]))
        self.assertEqual("我喜欢咖啡",self.dest.list(OWNER)[0]["text"])

    def test_cannot_restore_over_live_grants_and_failure_rolls_back(self):
        self.src.dispatch("POST","/memories",NOTE)
        self.dest.dispatch("POST","/memories",dict(NOTE,text="我喜欢咖啡"))
        data=self.export()
        pending=self.dest.dispatch("POST","/backup/preview",data)
        grant=self.dest.grant(dict(name="reader",role="reader",scope="all_self"))
        with self.assertRaises(Problem):
            self.dest.dispatch("POST","/backup/restore",dict(data,confirm=pending["confirm"]))
        self.dest.dispatch("DELETE","/connections/"+grant["id"],{})
        pending=self.dest.dispatch("POST","/backup/preview",data)
        with patch("personal_memory.backup.index.project", side_effect=RuntimeError("simulated crash")):
            with self.assertRaises(RuntimeError):
                self.dest.dispatch("POST","/backup/restore",dict(data,confirm=pending["confirm"]))
        self.assertEqual("我喜欢咖啡",self.dest.list(OWNER)[0]["text"])

    @unittest.skipUnless(sys.platform=="win32","Windows account protection")
    def test_disconnected_drive_does_not_lose_writes_and_catches_up_on_restart(self):
        with tempfile.TemporaryDirectory() as drive:
            status = self.src.dispatch("POST","/backup/enable",dict(directory=drive,password=PASSWORD))
            folder = Path(status["folder"])
            missing = folder.with_name("offline")
            folder.rename(missing)
            self.src.dispatch("POST","/memories",NOTE)
            self.assertIsNotNone(self.src.dispatch("GET","/backup",{})["error"])
            self.assertEqual(1,len(self.src.list(OWNER)))
            folder_after_retry = Library(self.src.path)
            self.assertIsNotNone(folder_after_retry.dispatch("GET","/backup",{})["error"])
            missing.rename(folder)
            folder_after_retry.vault.sync()
            self.assertIsNone(folder_after_retry.dispatch("GET","/backup",{})["error"])
            latest = sorted(folder.glob("*.shiyi"))[-1]
            data = dict(file=base64.b64encode(latest.read_bytes()).decode(),password=PASSWORD)
            self.assertEqual(1,self.dest.dispatch("POST","/backup/preview",data)["count"])

    @unittest.skipUnless(sys.platform=="win32","Windows account protection")
    def test_automatic_snapshots_rotation_and_external_folder(self):
        self.src.dispatch("POST","/memories",NOTE)
        remote=self.folder/"test sync"
        remote.mkdir()
        self.src.dispatch("POST","/backup/enable",dict(directory=str(remote),password=PASSWORD))
        self.src=Library(self.src.path)
        for i in range(14):
            self.src.dispatch("POST","/memories",dict(NOTE,text=f"记录 {i}"))
        state=self.src.dispatch("GET","/backup",{})
        self.assertNotIn(PASSWORD,str(state))
        self.assertEqual(12,len(state["local"]))
        exports=sorted(remote.rglob("*.shiyi"))
        self.assertEqual(12,len(exports))
        data=dict(file=base64.b64encode(exports[-1].read_bytes()).decode(),password=PASSWORD)
        self.assertEqual(15,self.dest.dispatch("POST","/backup/preview",data)["count"])
        key=state["local"][1]["id"]
        preview=self.src.dispatch("POST","/backup/preview",dict(local=key))
        self.src.dispatch("POST","/backup/restore",dict(local=key,confirm=preview["confirm"]))
        self.assertEqual(14,len(self.src.list(OWNER)))
        self.src.dispatch("POST","/backup/disable",{})
        after=list(remote.rglob("*.shiyi"))
        self.src.dispatch("POST","/memories",NOTE)
        self.assertEqual(after,list(remote.rglob("*.shiyi")))
        with self.assertRaises(Problem):
            self.src.dispatch("POST","/backup/preview",dict(local="../../one.db"))
