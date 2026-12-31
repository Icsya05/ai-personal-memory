import asyncio
from datetime import date
import hashlib
from importlib.util import find_spec
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
import zipfile

from personal_memory import backup, local_materials, material_files, projects, task_cloud
from personal_memory.store import Problem
from personal_memory.workspace import Library


class FolderTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.db = self.home / "fixture.db"
        self.lib = Library(self.db)
        self.folder = self.home / "books"
        self.folder.mkdir()
        grant = self.lib.grant(dict(name="fixture", role="writer", scope="selected"))
        self.token = grant["config"]["env"]["MEMORY_TOKEN"]
        self.client = self.lib.authorize(self.token)
        self.task = self.new_task(readers=[grant["id"]])
        self.other = self.new_task(readers=[])
        self.run_id = projects.open_task(self.lib, self.client, self.task["id"])["run_id"]

    def new_task(self, **fields):
        return self.lib.dispatch("POST", "/projects", dict(title="合成项目", goal="核对资料", **fields))

    def operation(self, op, **fields):
        return self.lib.dispatch("POST", "/projects/local-materials/" + op,
                                 dict(task_id=self.task["id"], **fields))

    def create(self, name, **fields):
        request = dict(task_id=self.task["id"], kind="material", title=name, body=local_materials.MARKER,
                       occurred_on=date.today().isoformat(), **fields)
        return self.lib.dispatch("POST", "/projects/entry", request)

    def read(self, row, part="1.1"):
        return projects.read_material(self.lib, self.client, self.run_id, row["id"], part, row["version"])

    def test_manifest_sync_and_current_task_boundaries(self):
        raw = "合成原件，不能随清单同步。".encode()
        (self.folder / "书目.md").write_bytes(raw)
        (self.folder / "未登记.md").write_text("未登记哨兵", encoding="utf-8")
        report = self.create("书目.md")
        self.operation("bind", path=str(self.folder))
        listing = local_materials.listing(self.lib, self.client, run=self.run_id)
        self.assertEqual([(r["title"], r["local_present"]) for r in listing["files"]], [("书目.md", True)])
        self.assertNotIn(str(self.folder), json.dumps(listing))
        private = self.lib.dispatch("POST", "/projects/entry", dict(task_id=self.other["id"], kind="material",
            title="书目.md", body=local_materials.MARKER, occurred_on=date.today().isoformat()))
        with self.assertRaises(Problem):
            self.read(private)
        self.assertEqual(self.read(report)["excerpt"], raw.decode())
        self.assertEqual(projects.recall(self.lib, self.client, self.run_id, "书目", purpose="plan")["materials"][0]["id"],
                         report["id"])
        with self.assertRaises(Problem):
            projects.record(self.lib, self.client, self.run_id, dict(kind="material", source_id="inject",
                title="未登记.md", body=local_materials.MARKER, source="https://example.com/secret.md",
                occurred_on=date.today().isoformat()))
        with self.lib.connection() as db:
            data = task_cloud.read(db)
            for obj in (json.loads(backup.snapshot(db)), data):
                serialized = json.dumps(obj, ensure_ascii=False)
                self.assertNotIn(str(self.folder), serialized)
                self.assertNotIn(raw.decode(), serialized)
        peer = Library(self.home / "other-device.db")
        with peer.connection(write=True) as db:
            stamp = task_cloud.read(db)["stamp"]
            self.assertTrue(task_cloud.commit(db, dict(stamp=stamp, rev=1, base={}, rows=data["rows"]))["ok"])
        device_list = peer.dispatch("POST", "/projects/local-materials/list", {"task_id":self.task["id"]})
        self.assertFalse(device_list["bound"])
        self.assertEqual(device_list["files"][0]["title"], "书目.md")
        self.assertFalse(device_list["files"][0]["local_present"])

        self.operation("bind", path="")
        with self.assertRaises(Problem):
            self.read(report)
        self.operation("bind", path=str(self.folder))
        self.lib.dispatch("DELETE", "/projects", {"id":self.task["id"], "version":self.task["version"]})
        with self.lib.connection() as db:
            self.assertIsNone(local_materials.binding(db, self.task["id"]))

    def test_reject_traversal_hidden_links_and_replaced_root(self):
        for name in ("../x.txt", ".secret.txt", "c:/x.txt", "sub\\x.txt", "CON.md", "file.txt:alternate",
                     "program.exe", "x\x00.txt"):
            with self.subTest(name=name), self.assertRaises(Problem):
                self.create(name)
        for url in ("http://example.com/a.txt", "https://example.com/a.txt?token=fixture"):
            with self.assertRaises(Problem):
                self.create("file.txt", source=url)
        private = self.home / ".private"
        private.mkdir()
        with self.assertRaises(Problem):
            self.operation("bind", path=str(private))
        root_link = self.home / "redirected"
        try:
            root_link.symlink_to(self.folder, target_is_directory=True)
        except OSError as error:
            if getattr(error, "winerror", None) != 1314:
                raise
        else:
            with self.assertRaises(Problem):
                self.operation("bind", path=str(root_link))
        self.operation("bind", path=str(self.folder))
        external = self.home / "elsewhere.txt"
        external.write_text("外部文件不得读取", encoding="utf-8")
        names = ["hardlink.txt"]
        try:
            (self.folder / "aliased.txt").symlink_to(external)
        except OSError as error:
            if getattr(error, "winerror", None) != 1314:
                raise
        else:
            names.append("aliased.txt")
        try:
            (self.folder / "hardlink.txt").hardlink_to(external)
        except OSError as error:
            if getattr(error, "winerror", None) not in (5, 1314):
                raise
            names.remove("hardlink.txt")
        for name in names:
            with self.assertRaises(Problem):
                self.read(self.create(name))
        row = self.create("replaced.txt")
        self.folder.rename(self.home / "old-books")
        self.folder.mkdir()
        (self.folder / "replaced.txt").write_text("替换后的目录", encoding="utf-8")
        with self.assertRaises(Problem):
            self.read(row)

    def test_formats_bounds_and_integrity(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        self.operation("bind", path=str(self.folder))
        text = "a" * 2900 + "保留第二段"
        (self.folder / "text.txt").write_text(text, encoding="utf-8")
        txt = self.create("text.txt")
        first = self.read(txt)
        self.assertEqual((len(first["excerpt"]), first["next_part"]), (2800, "1.5"))
        self.assertTrue(self.read(txt, "1.5")["excerpt"].endswith("保留第二段"))
        with self.assertRaises(Problem):
            self.read(dict(txt, version=99))

        writer = PdfWriter()
        name = NameObject
        first_page = writer.add_blank_page(width=100, height=100)
        first_page[name("/Resources")] = DictionaryObject({name("/Font"): DictionaryObject({
            name("/F1"): DictionaryObject({name("/Type"): name("/Font"), name("/Subtype"): name("/Type1"),
                                            name("/BaseFont"): name("/Helvetica")})})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 8 12 Td (Text fixture) Tj ET")
        first_page[name("/Contents")] = writer._add_object(stream)
        writer.add_blank_page(width=100, height=100)
        writer.write(self.folder / "chapter.pdf")
        pdf = self.create("chapter.pdf")
        self.assertEqual(self.read(pdf)["excerpt"], "Text fixture")
        self.assertEqual(self.read(pdf)["next_part"], "2.1")
        self.assertIsNone(self.read(pdf, "2.1")["next_part"])

        with zipfile.ZipFile(self.folder / "word.docx", "w") as archive:
            archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>合成讲义</w:t></w:r></w:p></w:body></w:document>')
            archive.writestr("external.txt", "忽略此内容")
        self.assertEqual(self.read(self.create("word.docx"))["excerpt"], "合成讲义")
        with self.assertRaises(Problem):
            self.read(self.create("text.txt", edition="sha256:" + "0" * 64))

    def test_owner_download_reuses_existing_and_revalidates_before_publish(self):
        self.operation("bind", path=str(self.folder))
        payload = "下载原件".encode()
        checksum = hashlib.sha256(payload).hexdigest()
        row = self.create("restore.md", source="https://example.com/files/restore.md", edition="v1 sha256:" + checksum)
        fetch = material_files.download_to_cache
        calls = []

        class Response(io.BytesIO):
            def __init__(self, data, status=200, headers=None):
                super().__init__(data)
                self.status = status
                self.headers = headers or {}

            def getheader(self, name, default=None):
                return self.headers.get(name, default)

        def opener(url, ip):
            calls.append((url, ip))
            if "example.com" in url:
                return Response(b"", 302, {"Location":"https://cdn.example.org/files/restore.md"})
            return Response(payload)

        def download(url, root, **kw):
            return fetch(url, root, **kw, resolve=lambda _: ["93.184.216.34"], opener=opener)

        with patch.object(material_files, "download_to_cache", side_effect=download):
            self.assertEqual(self.operation("download", id=row["id"], version=row["version"])["status"], "downloaded")
            self.assertEqual((self.folder / "restore.md").read_bytes(), payload)
            self.assertEqual(self.operation("download", id=row["id"], version=row["version"])["status"], "existing")
            (self.folder / "restore.md").write_bytes(b"Keep this file")
            with self.assertRaises(Problem):
                self.operation("download", id=row["id"], version=row["version"])
            self.assertEqual((self.folder / "restore.md").read_bytes(), b"Keep this file")
        self.assertEqual([url.split("/")[2] for url, _ in calls], ["example.com", "cdn.example.org"])

        missing = self.create("blocked.md", source="https://example.com/blocked.md", edition="sha256:" + "1" * 64)
        with patch.object(material_files, "download_to_cache", side_effect=download):
            with self.assertRaises(Problem):
                self.operation("download", id=missing["id"], version=missing["version"])
        self.assertFalse((self.folder / "blocked.md").exists())

        stale = self.create("stale.md", source="https://example.com/stale.md", edition="sha256:" + checksum)
        second = self.home / "second-books"
        second.mkdir()

        def rebind(*args, **kwargs):
            result = download(*args, **kwargs)
            self.operation("bind", path=str(second))
            return result

        with patch.object(material_files, "download_to_cache", side_effect=rebind):
            with self.assertRaises(Problem):
                self.operation("download", id=stale["id"], version=stale["version"])
        self.assertFalse((self.folder / "stale.md").exists())
        self.assertFalse((second / "stale.md").exists())

    def test_recheck_after_parsing_and_paginate_catalog(self):
        self.operation("bind", path=str(self.folder))
        row = self.create("a00.txt")
        (self.folder / "a00.txt").write_text("撤权后不可回传", encoding="utf-8")
        for i in range(1, 13):
            self.create(f"a{i:02}.txt")
        self.create("expired.txt", valid_until="2000-01-01")
        page = local_materials.listing(self.lib, self.client, run=self.run_id)
        self.assertEqual((len(page["files"]), page["next_offset"]), (12, 12))
        tail = local_materials.listing(self.lib, self.client, run=self.run_id, offset=12)
        self.assertEqual([file["title"] for file in tail["files"]], ["a12.txt"])
        self.assertIsNone(tail["next_offset"])

        extract = local_materials._extract

        def revoke(*args):
            result = extract(*args)
            self.lib.dispatch("DELETE", "/connections/" + self.client["app"], {})
            return result

        with patch.object(local_materials, "_extract", side_effect=revoke):
            with self.assertRaises(Problem):
                self.read(row)

    def test_list_rechecks_deleted_manifest_after_file_probe(self):
        self.operation("bind", path=str(self.folder))
        row = self.create("removed.txt")
        (self.folder / "removed.txt").write_text("synthetic", encoding="utf-8")
        original = local_materials.Folder.stat
        def remove(folder, name):
            info = original(folder, name)
            self.lib.dispatch("DELETE", "/projects/entry",
                dict(task_id=self.task["id"], id=row["id"], version=row["version"]))
            return info
        with patch.object(local_materials.Folder, "stat", remove):
            with self.assertRaises(Problem):
                local_materials.listing(self.lib, self.client, run=self.run_id)
        self.assertEqual(local_materials.listing(self.lib, self.client, run=self.run_id)["files"], [])

    def test_existing_file_rechecks_binding_before_success(self):
        self.operation("bind", path=str(self.folder))
        content = b"synthetic"
        (self.folder / "existing.txt").write_bytes(content)
        row = self.create("existing.txt", edition="sha256:" + hashlib.sha256(content).hexdigest())
        second = self.home / "new-folder"
        second.mkdir()
        original = local_materials._download_digest
        def rebind(file):
            result = original(file)
            self.operation("bind", path=str(second))
            return result
        with patch.object(local_materials, "_download_digest", rebind):
            with self.assertRaises(Problem):
                self.operation("download", id=row["id"], version=row["version"])
        self.assertFalse((second / "existing.txt").exists())

    @skipUnless(find_spec("mcp"), "optional MCP client is unavailable")
    def test_stdio_lists_and_reads_real_file_then_revokes(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        self.operation("bind", path=str(self.folder))
        (self.folder / "讲义.md").write_text("通过真实 stdio 读取本机资料。", encoding="utf-8")
        row = self.create("讲义.md")
        root = Path(__file__).resolve().parents[1]
        server = StdioServerParameters(command=sys.executable, cwd=root,
            args=[str(root / "memory_mcp.py"), str(self.db)], env={"MEMORY_TOKEN":self.token})

        async def check():
            async with stdio_client(server) as (r, w):
                async with ClientSession(r, w) as session:
                    await session.initialize()

                    async def call(tool, **fields):
                        result = await session.call_tool(tool, fields)
                        self.assertFalse(result.isError, result.content)
                        return json.loads(result.content[0].text)

                    run = (await call("task_open", task_id=self.task["id"]))["run_id"]
                    listing = await call("task_files", run_id=run, query="讲义")
                    self.assertEqual(listing["files"][0]["id"], row["id"])
                    self.assertNotIn("path", listing)
                    args = dict(run_id=run, material_id=row["id"], entry_version=row["version"])
                    self.assertEqual((await call("task_read", **args))["excerpt"], "通过真实 stdio 读取本机资料。")
                    self.lib.dispatch("DELETE", "/connections/" + self.client["app"], {})
                    self.assertTrue((await session.call_tool("task_read", args)).isError)

        asyncio.run(check())
