"""Build an independently signed Android test APK that cannot replace the normal app."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = "app.shiyi.memory.mcpfixture"


def verify(apk, build_tools, expected_signer):
    aapt = build_tools / ("aapt.exe" if os.name == "nt" else "aapt")
    manifest = subprocess.check_output([str(aapt), "dump", "xmltree", str(apk),
                                        "AndroidManifest.xml"], encoding="utf-8")
    fields = {
        "package": (r'^\s*A: package="([^"]+)"', FIXTURE),
        "instrumentation target": (r'^\s*A: android:targetPackage\(0x[\da-f]+\)="([^"]+)"', FIXTURE),
    }
    for name, (pattern, expected) in fields.items():
        if re.findall(pattern, manifest, re.MULTILINE) != [expected]:
            raise SystemExit(f"Unexpected fixture APK {name}")
    verification = subprocess.check_output(
        ["java", "-jar", str(build_tools / "lib/apksigner.jar"), "verify",
         "--print-certs", str(apk)], encoding="utf-8")
    signers = re.findall(r"^Signer #\d+ certificate SHA-256 digest: ([\da-f]+)$",
                         verification, re.MULTILINE)
    if signers != [expected_signer]:
        raise SystemExit("APK signature does not match the temporary fixture key")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("platform", "build-tools", "zxing", "out"):
        parser.add_argument("--" + name, type=lambda value: Path(value).resolve(), required=True)
    parser.add_argument("--http-deps",type=lambda value:Path(value).resolve(),default=Path.home()/".cache/memory-build/android-http-deps")
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="shiyi-fixture-apk-") as directory:
        work = Path(directory)
        android = work / "android"
        shutil.copytree(ROOT / "android", android)
        shutil.copyfile(android / "LocalAcceptance.java", android / "src/app/shiyi/memory/LocalAcceptance.java")
        manifest = android / "AndroidManifest.xml"
        contents = manifest.read_text(encoding="utf-8")
        if 'package="app.shiyi.memory"' not in contents:
            raise SystemExit("Unexpected source manifest package")
        contents = contents.replace('package="app.shiyi.memory"', f'package="{FIXTURE}"', 1)
        for activity in ("MainActivity", "ScanActivity", "MaterialProvider", "UpdateProvider"):
            contents = contents.replace(f'android:name=".{activity}"',
                                        f'android:name="app.shiyi.memory.{activity}"')
        contents = contents.replace('android:authorities="app.shiyi.memory.material"',f'android:authorities="{FIXTURE}.material"')
        contents = contents.replace('android:label="拾忆"', 'android:label="拾忆（合成验收）"')
        contents = contents.replace('android:authorities="app.shiyi.memory.updates"', f'android:authorities="{FIXTURE}.updates"')
        contents = contents.replace("</manifest>",
            '  <instrumentation android:name="app.shiyi.memory.LocalAcceptance" '
            f'android:targetPackage="{FIXTURE}"/>\n</manifest>')
        manifest.write_text(contents, encoding="utf-8")
        tools = work / "tools"
        tools.mkdir()
        for name in ("build_android.py","android_http_deps.py","android_http_lock.json"):
            shutil.copyfile(ROOT / "tools" / name,tools / name)
        web = work / "personal_memory/web"
        web.mkdir(parents=True)
        guide = work / "docs/guide"
        guide.mkdir(parents=True)
        shutil.copyfile(ROOT / "docs/guide/shiyi-memory-rules.txt", guide / "shiyi-memory-rules.txt")
        for name in ("reference-ui.js","reference-ui.css","memory-rules.js","cloud.js", "cloud.css", "methods.json", "transfer.json", "update.js", "update-config.json"):
            shutil.copyfile(ROOT / "personal_memory/web" / name, web / name)
        env = {**os.environ, "SHIYI_STORE_PASSWORD": secrets.token_urlsafe(24)}
        env.pop("SHIYI_DEFAULT_PROJECT_FILE", None)
        keystore = work / "fixture.p12"
        subprocess.run(["keytool", "-genkeypair", "-storetype", "PKCS12", "-keystore", str(keystore),
                        "-storepass:env", "SHIYI_STORE_PASSWORD", "-alias", "android-fixture",
                        "-keyalg", "RSA", "-keysize", "2048", "-validity", "30",
                        "-dname", "CN=Shiyi Synthetic Test"], env=env, check=True)
        certificate = subprocess.check_output(
            ["keytool", "-exportcert", "-keystore", str(keystore), "-storepass:env",
             "SHIYI_STORE_PASSWORD", "-alias", "android-fixture"], env=env)
        candidate = work / "candidate.apk"
        subprocess.run([sys.executable, "-X", "utf8", str(tools / "build_android.py"),
                        "--platform", str(args.platform), "--build-tools", str(args.build_tools),
                        "--zxing", str(args.zxing), "--http-deps",str(args.http_deps), "--keystore", str(keystore), "--out", str(candidate)],
                       env=env, check=True)
        verify(candidate, args.build_tools, sha256(certificate).hexdigest())
        shutil.copyfile(candidate, args.out)
        print(f"Verified fixture package, instrumentation target and temporary signature: {args.out}")


if __name__ == "__main__":
    main()
