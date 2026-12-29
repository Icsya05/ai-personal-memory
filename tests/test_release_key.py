"""Synthetic current-Windows-user release signing key round-trip."""
import tempfile,unittest
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from personal_memory.updates import REPO,sign_manifest,verify_manifest
class ReleaseKeyTest(unittest.TestCase):
    def test_create_reload_and_sign_without_plaintext_file(self):
        from tools.provision_update_key import create_or_load,load_dpapi_key
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"release.dpapi"
            key=create_or_load(path)
            snapshot=path.read_bytes()
            self.assertNotIn(b"PRIVATE KEY",snapshot)
            self.assertEqual(key.public_key().public_numbers(),load_dpapi_key(path).public_key().public_numbers())
            self.assertEqual(key.public_key().public_numbers(),create_or_load(path).public_key().public_numbers())
            self.assertEqual(snapshot,path.read_bytes())
            manifest=dict(schema=1,repo=REPO,version="0.7.0-preview.9",tag="v0.7.0-preview.9",assets={
                "windows":dict(name="Shiyi-Setup.exe",bytes=3,sha256="a"*64)})
            raw=sign_manifest(manifest,key)
            public=key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
            self.assertEqual(verify_manifest(raw,public,"0.7.0-preview.8","windows").version,manifest["version"])
if __name__=="__main__":unittest.main()
