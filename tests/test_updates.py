"""Synthetic release key and asset; never accesses production signing material."""
import base64
import hashlib
import json
import unittest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

class UpdateManifestTests(unittest.TestCase):
    def setUp(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public = self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.payload = {"schema":1,"repo":"Icsya05/ai-personal-memory","version":"0.7.0-preview.9",
                        "tag":"v0.7.0-preview.9","assets":{
                          "windows":{"name":"Shiyi-Setup.exe","bytes":3,"sha256":hashlib.sha256(b"abc").hexdigest()},
                          "android":{"name":"Shiyi.apk","bytes":3,"sha256":hashlib.sha256(b"apk").hexdigest(),"version_code":13}}}
    def signed(self, payload=None):
        raw=json.dumps(payload or self.payload,separators=(",",":"),ensure_ascii=True).encode()
        return json.dumps({"payload":base64.b64encode(raw).decode(),"signature":base64.b64encode(self.key.sign(raw,ec.ECDSA(hashes.SHA256()))).decode()}).encode()
    def verify(self, envelope=None, current="0.7.0-preview.8", platform="windows", android_code=12, key=None):
        from personal_memory.updates import verify_manifest
        return verify_manifest(envelope or self.signed(),key or self.public,current,platform,android_code)
    def test_signed_update(self):
        self.assertEqual(self.verify().name,"Shiyi-Setup.exe")
        self.assertEqual(self.verify(platform="android").version_code,13)
    def test_tampering(self):
        blob=json.loads(self.signed())
        blob["payload"]=base64.b64encode(b"{}").decode()
        with self.assertRaises(ValueError): self.verify(json.dumps(blob).encode())
        bad=ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
        with self.assertRaises(ValueError): self.verify(key=bad)
    def test_no_downgrade_or_preview_on_stable(self):
        for current in ("0.7.0-preview.9","0.7.0","0.6.0"):
            with self.subTest(current=current),self.assertRaises(ValueError):self.verify(current=current)
        with self.assertRaises(ValueError): self.verify(platform="android",android_code=13)
        self.payload.update(version="0.7.0",tag="v0.7.0")
        self.assertEqual(self.verify().version,"0.7.0")
    def test_invalid_signed_fields(self):
        for key,value in [("name","../Setup.exe"),("name","https://bad.invalid/x.exe"),("name","file.apk"),("bytes",0),("bytes",536870913),("sha256","00")]:
            inital=self.payload["assets"]["windows"][key]
            self.payload["assets"]["windows"][key]=value
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):self.verify()
            self.payload["assets"]["windows"][key]=inital
        self.payload["repo"]="someone/other"
        with self.assertRaises(ValueError): self.verify()
    def test_download_path_and_redirect(self):
        from personal_memory.updates import release_url, trusted_download_url
        url=release_url("v0.7.0-preview.9","Shiyi-Setup.exe")
        self.assertTrue(trusted_download_url(url))
        self.assertTrue(trusted_download_url("https://release-assets.githubusercontent.com/github-production-release-asset-2e65be/1?fixture=true"))
        for bad in ("http://github.com/Icsya05/ai-personal-memory/releases/download/v0.7.0-preview.9/Shiyi-Setup.exe",
                    "https://github.com/evil/other/releases/download/v1.0.0/x.exe",
                    "https://github.com@evil.invalid/x","https://release-assets.githubusercontent.com.evil.invalid/x",
                    "https://release-assets.githubusercontent.com:81/x","https://github.com/Icsya05/ai-personal-memory/releases/download/v1.0.0/../x"):
            with self.subTest(bad=bad):self.assertFalse(trusted_download_url(bad))
    def test_asset_size_and_hash(self):
        from personal_memory.updates import save_verified
        import io,tempfile
        from pathlib import Path
        asset=self.verify()
        with tempfile.TemporaryDirectory() as folder:
            out=save_verified(io.BytesIO(b"abc"),asset,Path(folder))
            self.assertEqual(out.read_bytes(),b"abc")
            for candidate in (b"abd",b"ab",b"abcd"):
                with self.assertRaises(ValueError):save_verified(io.BytesIO(candidate),asset,Path(folder))
            self.assertEqual(list(Path(folder).glob("*.partial")),[])
    def test_discovery_uses_only_exact_signed_release(self):
        from personal_memory.updates import discover_update,RELEASES_API,release_url,MANIFEST_NAME
        import io
        tag=self.payload["tag"]
        items=[{"tag_name":"v0.8.0","draft":True,"prerelease":False,"assets":[]},
               {"tag_name":tag,"draft":False,"prerelease":True,"assets":[{"name":MANIFEST_NAME,"browser_download_url":release_url(tag,MANIFEST_NAME)}]}]
        calls=[]
        def open_fixture(url):
            calls.append(url)
            if url==RELEASES_API:return io.BytesIO(json.dumps(items).encode())
            self.assertEqual(url,release_url(tag,MANIFEST_NAME))
            return io.BytesIO(self.signed())
        asset=discover_update(self.public,"0.7.0-preview.8","windows",opener=open_fixture)
        self.assertEqual(asset.version,self.payload["version"])
        self.assertEqual(len(calls),2)
    def test_unconfigured_update_endpoint_and_owner_auth(self):
        import tempfile,threading
        from pathlib import Path
        from urllib.error import HTTPError
        from personal_memory.workspace import serve
        from personal_memory.client import Client
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder,patch("personal_memory.workspace.WEB",Path(folder)):
            (Path(folder)/"update-config.json").write_text(json.dumps({"version":"0.7.0-preview.8","public_key_spki":""}),encoding="utf-8")
            self._check_unconfigured_update_endpoint(folder,serve,Client)

    def _check_unconfigured_update_endpoint(self,folder,serve,Client):
        import threading
        from pathlib import Path
        from urllib.error import HTTPError
        with serve(Path(folder)/"test.sqlite3") as server:
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            try:
                base,key=server.link.split("#")
                ui=Client(base,key)
                with self.assertRaises(HTTPError) as err:Client(base,"bad").request("GET","/update/info")
                self.assertEqual(err.exception.code,401)
                state=ui.request("GET","/update/info")
                self.assertEqual(state["current"],"0.7.0-preview.8")
                self.assertFalse(state["enabled"])
                with self.assertRaises(HTTPError):ui.request("POST","/update/install",{"version":"0.7.0-preview.9"})
                with self.assertRaises(HTTPError):ui.request("POST","/update/check",{"url":"https://bad.invalid"})
            finally:server.shutdown();t.join();server.server_close()
    def test_notice_requires_verified_pending_and_persists_only_dismissed_version(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from personal_memory.updates import UpdateService, ReleaseAsset
        from personal_memory.store import Problem
        with tempfile.TemporaryDirectory() as folder:
            config=Path(folder)/"config.json"
            config.write_text(json.dumps({"version":"0.7.0-preview.8", "public_key_spki":base64.b64encode(self.public).decode()}))
            directory=Path(folder)/"updates"
            service=UpdateService(config,directory)
            self.assertFalse(service.info()["notice"])
            with self.assertRaises(Problem):
                service.dispatch("POST","/update/dismiss",{"version":"0.7.0-preview.9"})
            asset=self.verify()
            with patch("personal_memory.updates.discover_update",return_value=asset):
                self.assertTrue(service.dispatch("POST","/update/check",{})["notice"])
                self.assertFalse(service.dispatch("POST","/update/dismiss",{"version":asset.version})["notice"])
                fresh=UpdateService(config,directory)
                self.assertFalse(fresh.dispatch("POST","/update/check",{})["notice"])
                self.assertEqual(fresh.info()["available"],asset.version)
            newer=ReleaseAsset("0.7.0-preview.10","v0.7.0-preview.10",asset.name,asset.size,asset.sha256)
            with patch("personal_memory.updates.discover_update",return_value=newer):
                self.assertTrue(fresh.dispatch("POST","/update/check",{})["notice"])
            with patch("personal_memory.updates.discover_update",side_effect=ValueError):
                with self.assertRaises(Problem):
                    fresh.dispatch("POST","/update/check",{})
                self.assertIsNone(fresh.info()["available"])
                self.assertFalse(fresh.info()["notice"])

    def test_installed_grant_uses_fixed_bridge_without_affecting_portable(self):
        import tempfile,sys,os
        from pathlib import Path
        from unittest.mock import patch
        from personal_memory.workspace import Library
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            base=root/"Programs"/"Shiyi"
            version=base/"0.7.0-preview.8";version.mkdir(parents=True)
            (version/"MemoryMCP.exe").touch();(base/"MemoryMCP.exe").touch()
            (base/"active-version.txt").write_text(version.name)
            store=Library(root/"test.sqlite3")
            with patch.dict(os.environ,{"LOCALAPPDATA":folder}),patch.object(sys,"frozen",True,create=True),patch.object(sys,"executable",str(version/"Shiyi.exe")):
                grant=store.grant({"name":"fixture","role":"reader","scope":"selected"})
                self.assertEqual(Path(grant["config"]["command"]),base/"MemoryMCP.exe")
            portable=root/"Portable";portable.mkdir()
            with patch.object(sys,"frozen",True,create=True),patch.object(sys,"executable",str(portable/"Shiyi.exe")):
                grant=store.grant({"name":"portable-fixture","role":"reader","scope":"selected"})
                self.assertEqual(Path(grant["config"]["command"]),portable/"MemoryMCP.exe")
if __name__=="__main__":unittest.main()
