"""Verify release installer metadata, bundled portable content and source config."""
import tempfile,unittest
from pathlib import Path
from zipfile import ZipFile
from tools.build_windows_installer import build
class ReleaseArtifactCheck(unittest.TestCase):
    def test_installer_contains_exact_bundle(self):
        from tools.check_release_artifacts import verify_windows_setup
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);bundle=root/"portable.zip";setup=root/"Setup.exe"
            with ZipFile(bundle,"w") as z:
                z.writestr("PersonalMemory/拾忆.exe",b"synthetic")
                z.writestr("PersonalMemory/MemoryMCP.exe",b"synthetic")
                z.writestr("PersonalMemory/_internal/personal_memory/web/index.html","synthetic")
            build(bundle,setup,"0.7.0-preview.9")
            self.assertTrue(verify_windows_setup(setup,bundle,"0.7.0-preview.9"))
            with self.assertRaises(ValueError):verify_windows_setup(setup,bundle,"0.7.0-preview.10")
            with bundle.open("ab") as f:f.write(b"changed")
            with self.assertRaises(ValueError):verify_windows_setup(setup,bundle,"0.7.0-preview.9")
if __name__=="__main__":unittest.main()
