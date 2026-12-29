"""Release preflight for the signed Android APK; no production key is used in tests."""
import unittest
class AndroidReleaseChecks(unittest.TestCase):
    def test_parse_package_identity_and_signer(self):
        from tools.sign_android_interactive import package_identity, signer_fingerprint
        badging="package: name='app.shiyi.memory' versionCode='13' versionName='0.7.0-preview.9' platformBuildVersionName='15'\n"
        self.assertEqual(package_identity(badging),("app.shiyi.memory",13,"0.7.0-preview.9"))
        with self.assertRaises(ValueError): package_identity("package: name='bad' versionCode='x'")
        fp="ab"*32
        self.assertEqual(signer_fingerprint("Signer #1 certificate SHA-256 digest: "+fp+"\n"),fp)
        with self.assertRaises(ValueError): signer_fingerprint("Signer #1 certificate SHA-256 digest: "+fp+"\nSigner #2 certificate SHA-256 digest: "+fp+"\n")
    def test_manifest_and_private_config(self):
        from xml.etree import ElementTree
        from pathlib import Path
        from tools.sign_android_interactive import manifest_identity, load_public_config
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            p=Path(d)/"manifest.xml"
            p.write_text('<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="app.shiyi.memory" android:versionCode="13" android:versionName="0.7.0-preview.9"/>')
            self.assertEqual(manifest_identity(p),("app.shiyi.memory",13,"0.7.0-preview.9"))
            q=Path(d)/"config.txt";q.write_text("a"*20+":sb_publishable_"+"z"*25)
            self.assertTrue(load_public_config(q).startswith("a"*20))
            q.write_text("a"*20+":sb_secret_"+"z"*25)
            with self.assertRaises(ValueError):load_public_config(q)
if __name__=="__main__":unittest.main()
