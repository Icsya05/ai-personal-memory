import json
import ssl
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler

from personal_memory.workspace import Library, OWNER


class PhoneTest(unittest.TestCase):
    def test_grant_scope_and_revocation(self):
        from personal_memory.phone import Phone
        with tempfile.TemporaryDirectory() as tmp:
            library = Library(Path(tmp)/"test.db")
            data = dict(topic="旅行", text="向往山林", subject="self", occurred_on="2026-01-01")
            _, private = library.create(dict(data, source_id="home"), OWNER)
            phone = Phone(library)
            try:
                config = phone.open(dict(name="mobile", role="writer", scope="selected"), "127.0.0.1")
                address, pin, token = config["code"].split("|")
                self.assertEqual(len(pin), 64)
                ctx = ssl.create_default_context(cadata=phone.pem)
                http = build_opener(ProxyHandler({}), HTTPSHandler(context=ctx))
                def post(path, body, key=token):
                    req = Request(address+path, data=json.dumps(body).encode(),
                                  headers={"Authorization":"Bearer "+key})
                    with http.open(req, timeout=5) as res:
                        return json.load(res)
                with self.assertRaises(HTTPError):
                    post("/list", {}, "invalid")
                self.assertEqual([],post("/list", {})["memories"])
                post("/write", dict(data, source_id="mine"))
                self.assertEqual(1,len(post("/list", {})["memories"]))
                self.assertEqual(1,len(post("/search", {"query":"旅行"})["evidence"]))
                with self.assertRaises(HTTPError):
                    post("/write", dict(data, source_id="other", readers=["bad"]))
                library.dispatch("DELETE","/connections/"+config["id"],{})
                with self.assertRaises(HTTPError):
                    post("/list", {})
            finally:
                phone.close()
