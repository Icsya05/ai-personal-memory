import tempfile
import unittest
from datetime import date
from pathlib import Path
from personal_memory.workspace import Library

class ReferenceCatalog(unittest.TestCase):
    def test_reference_body_stays_separate_and_chunks_losslessly(self):
        with tempfile.TemporaryDirectory() as folder:
            lib=Library(Path(folder)/"synthetic.db")
            def add(topic,subject,kind,body=None,until=None):
                args=dict(topic=topic,text="Short summary",subject=subject,kind=kind,occurred_on="2025-01-01")
                if until:args["valid_until"]=until
                ident=lib.dispatch("POST","/memories",args)["id"]
                if body is not None:
                    with lib.connection(write=True) as db:
                        db.execute("INSERT INTO notion_documents VALUES(?,?,?,?)",(ident,"Synthetic notes",'{"private":"do not export"}',body))
                return ident
            original="# Source note\n\n"+"普通参考资料"*1800+"\n\n## End\nFinal paragraph"
            ident=add("Synthetic note","reference","knowledge",original)
            short=add("Standalone reference","reference","knowledge")
            add("Private credential","reference","knowledge","password: synthetic-secret")
            add("Expired source","reference","knowledge","Old","2025-01-02")
            add("Personal fact","self","experience","Not a reference")
            catalog=lib.dispatch("GET","/references/catalog",{})
            self.assertEqual({x["document_id"] for x in catalog["documents"]},{ident,short})
            self.assertTrue(all(x["subject"]=="reference" for x in catalog["documents"]))
            chunks=[x for x in catalog["chunks"] if x["document_id"]==ident]
            self.assertGreater(len(chunks),1)
            self.assertEqual("".join(x["text"] for x in chunks),original)
            self.assertTrue(all(len(x["text"])<=7500 and len(x["text"].encode("utf-8"))<=24000 for x in chunks))
            self.assertEqual(catalog["excluded_credentials"],1)
            self.assertNotIn("do not export",str(catalog))
            self.assertNotIn("synthetic-secret",str(catalog))
            self.assertEqual(catalog,lib.dispatch("GET","/references/catalog",{}))
            ordinary=lib.dispatch("GET","/cloud/read",{})["records"]
            self.assertTrue(next(x for x in ordinary if x["id"]==ident)["deleted"])
            with lib.connection() as db:
                self.assertEqual(db.execute("SELECT body FROM notion_documents WHERE memory_id=?",(ident,)).fetchone()[0],original)

    def test_http_catalog_requires_owner_bearer(self):
        import threading
        from urllib.error import HTTPError
        from personal_memory.workspace import serve
        from personal_memory.client import Client
        with tempfile.TemporaryDirectory() as folder, serve(Path(folder)/"test.db") as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            try:
                base,key=server.link.split("#")
                with self.assertRaises(HTTPError) as err:
                    Client(base,"bad").request("GET","/references/catalog")
                self.assertEqual(err.exception.code,401)
                self.assertEqual(Client(base,key).request("GET","/references/catalog")["documents"],[])
            finally:server.shutdown();worker.join()
