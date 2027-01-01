"""Keep the staged release identity consistent across desktop and Android."""
import json
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
ANDROID = "{http://schemas.android.com/apk/res/android}"


class ReleaseIdentityTest(unittest.TestCase):
    def test_staged_identity_advances_preview13(self):
        config = json.loads((ROOT / "personal_memory/web/update-config.json").read_text(encoding="utf-8"))
        manifest = ET.parse(ROOT / "android/AndroidManifest.xml").getroot()
        self.assertEqual(manifest.attrib[ANDROID + "versionName"], config["version"])
        self.assertGreater(int(manifest.attrib[ANDROID + "versionCode"]), 17)
        self.assertEqual(manifest.attrib["package"], "app.shiyi.memory")
