import io
from pathlib import Path
import tempfile
import unittest
import zipfile
import stat
from personal_memory.material_files import validate_url, safe_extract

def zipped(items):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        for name,value in items:
            z.writestr(name,value)
    buf.seek(0)
    return buf

class FileReferenceTests(unittest.TestCase):
    def test_https_url_without_credentials(self):
        self.assertEqual(validate_url("https://example.com/book.zip?version=1"),"https://example.com/book.zip?version=1")
        for u in ("file:///C:/foo","http://example.com/file","https://user:pass@example.com/file","https://127.0.0.1/file","https://localhost/file","https://example.com\\@evil.test/files"):
            with self.assertRaises(ValueError):validate_url(u)
    def test_extract_into_new_local_cache(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"cache"
            safe_extract(zipped([("book/chapter.txt","hello"),("book/notes.md","note")]),out)
            self.assertEqual((out/"book/chapter.txt").read_text(),"hello")
            self.assertEqual((out/"book/notes.md").read_text(),"note")
    def test_zip_path_traversal_and_aliases(self):
        with tempfile.TemporaryDirectory() as d:
            for i,name in enumerate(("../escaped.txt","/absolute.txt","C:/evil.txt","book\\..\\escaped.txt","CON.txt","book/.. /bad.txt")):
                out=Path(d)/("bad"+str(i))
                with self.assertRaises(ValueError):safe_extract(zipped([(name,"bad")]),out)
                self.assertFalse(out.exists())
            self.assertFalse((Path(d)/"escaped.txt").exists())
    def test_symlink_size_and_overwrite_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); info=zipfile.ZipInfo("shortcut");info.create_system=3;info.external_attr=(stat.S_IFLNK|0o777)<<16
            for i,archive in enumerate((zipped([(info,"../target")]),zipped([("large.txt","a"*20)]))):
                with self.assertRaises(ValueError):safe_extract(archive,root/("bad"+str(i)),max_total=10)
            (root/"existing").mkdir()
            (root/"existing"/"keep.txt").write_text("keep")
            with self.assertRaises(FileExistsError):safe_extract(zipped([("keep.txt","overwrite")]),root/"existing")
            self.assertEqual((root/"existing"/"keep.txt").read_text(),"keep")
    def test_duplicate_case_folded_paths(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):safe_extract(zipped([("BOOK.txt","a"),("book.txt","b")]),Path(d)/"dup")
if __name__=="__main__":unittest.main()
