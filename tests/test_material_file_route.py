import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from personal_memory.workspace import Library
from personal_memory.store import Problem
from personal_memory import material_files

class MaterialRouteTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib=Library(Path(temp.name)/"fixture.db")
        self.t=self.lib.dispatch("POST","/projects",{"title":"文件任务","goal":"合成测试","readers":[]})["id"]
        self.other=self.lib.dispatch("POST","/projects",{"title":"另一个任务","goal":"合成测试","readers":[]})["id"]
        self.buffer=io.BytesIO()
        with zipfile.ZipFile(self.buffer,"w") as z:z.writestr("chapter.txt","fixture")
        self.payload=self.buffer.getvalue()
        self.digest=hashlib.sha256(self.payload).hexdigest()
        self.row=self.lib.dispatch("POST","/projects/entry",{"task_id":self.t,"kind":"material","title":"教材","body":"外部资料引用","source":"https://example.com/book.zip","edition":"v1 sha256:"+self.digest,"occurred_on":"2026-01-01"})
        self.calls=[]
    def fake_download(self,url,root,**kw):
        self.calls.append((url,kw))
        p=Path(root)/"objects";p.mkdir(exist_ok=True)
        file=p/self.digest;file.write_bytes(self.payload);return file
    def request(self,path="material-download",**overrides):
        data={"task_id":self.t,"id":self.row["id"],"version":self.row["version"],**overrides}
        return self.lib.dispatch("POST","/projects/"+path,data)
    def test_route_uses_only_saved_url_version_and_checksum(self):
        with patch.object(material_files,"download_to_cache",side_effect=self.fake_download):
            result=self.request()
            self.assertEqual(self.calls[0][0],"https://example.com/book.zip")
            self.assertEqual(self.calls[0][1]["expected_sha256"],self.digest)
            p=Path(result["path"]);self.assertEqual(p.suffix,".zip")
            self.assertEqual(p.read_bytes(),self.payload);self.assertEqual(result["sha256"],self.digest)
            self.assertTrue(result["can_extract"])
            x=self.request("material-extract")
            self.assertEqual((Path(x["path"])/"chapter.txt").read_text(),"fixture")
            # cannot substitute incoming URL / entry version / task
            for bad in ({"url":"https://evil.test/file"},{"version":999},{"task_id":self.other}):
                with self.assertRaises(Problem):self.request(**bad)
            self.assertEqual(len(self.calls),2)
    def test_only_material_and_https(self):
        with patch.object(material_files,"download_to_cache",side_effect=self.fake_download):
            r=self.lib.dispatch("POST","/projects/entry",{"task_id":self.t,"kind":"progress","title":"进度","body":"xx","occurred_on":"2026-01-01"})
            with self.assertRaises(Problem):self.request(id=r["id"],version=r["version"])
            r=self.lib.dispatch("POST","/projects/entry",{"task_id":self.t,"kind":"material","title":"本地文字","body":"xx","source":"课本第2页","occurred_on":"2026-01-01"})
            with self.assertRaises(Problem):self.request(id=r["id"],version=r["version"])
            self.assertEqual(self.calls,[])
    def test_stale_during_fetch_never_publish_result(self):
        def changed(url,root,**kw):
            p=self.fake_download(url,root,**kw)
            with self.lib.connection(write=True) as db:
                db.execute("UPDATE project_entries SET version=version+1 WHERE id=?",(self.row["id"],))
            return p
        with patch.object(material_files,"download_to_cache",side_effect=changed):
            with self.assertRaises(Problem):self.request()
if __name__=="__main__":unittest.main()
