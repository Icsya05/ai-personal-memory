"""Build and verify a release APK with the original signer; interactive key password."""
import argparse
import base64
import getpass
import json
import os
import re
import subprocess
import sys
import tempfile
import warnings
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from personal_memory.updates import version_key

ROOT=Path(__file__).resolve().parents[1]
NS="{http://schemas.android.com/apk/res/android}"
PACKAGE="app.shiyi.memory"

def package_identity(badging):
    matches=re.findall(r"^package: name='([^']+)' versionCode='([0-9]+)' versionName='([^']+)'",badging,re.M)
    if len(matches)!=1:raise ValueError("APK package identity unavailable")
    name,code,version=matches[0]
    return name,int(code),version

def signer_fingerprint(output):
    matches=re.findall(r"^Signer #[0-9]+ certificate SHA-256 digest: ([0-9a-fA-F]{64})\s*$",output,re.M)
    if len(matches)!=1:raise ValueError("Expected exactly one APK release signer")
    return matches[0].lower()

def manifest_identity(path):
    node=ElementTree.parse(path).getroot()
    return node.attrib["package"],int(node.attrib[NS+"versionCode"]),node.attrib[NS+"versionName"]

def load_public_config(path):
    value=Path(path).read_text(encoding="utf-8-sig").strip()
    if not re.fullmatch(r"[a-z0-9]{20}:sb_publishable_[A-Za-z0-9_-]{12,200}",value):
        raise ValueError("Expected only a Supabase project ref and public publishable key")
    return value

def valid_update_config(path,version):
    config=json.loads(Path(path).read_text(encoding="utf-8"))
    if config.get("version")!=version:raise ValueError("Update configuration version mismatch")
    public=config.get("public_key_spki")
    if not isinstance(public,str) or not public:raise ValueError("Release update trust key is not pinned")
    key=serialization.load_der_public_key(base64.b64decode(public,validate=True))
    if not isinstance(key,ec.EllipticCurvePublicKey) or not isinstance(key.curve,ec.SECP256R1):
        raise ValueError("Release trust key must be P-256")
    return config

def read_output(args):
    return subprocess.check_output([str(v) for v in args],cwd=ROOT,encoding="utf-8",errors="replace",stderr=subprocess.STDOUT)

def verify_apk(path,tools,expected,cert,*,config=None,project=None):
    badging=read_output([tools/"aapt.exe","dump","badging",path])
    if package_identity(badging)!=expected:raise ValueError("Wrong APK package/version/versionCode")
    result=read_output(["java","-jar",tools/"lib/apksigner.jar","verify","--verbose","--print-certs",path])
    if signer_fingerprint(result)!=cert:raise ValueError("APK certificate does not match the original release")
    if config is not None:
        with ZipFile(path) as archive:
            if archive.testzip() is not None:raise ValueError("APK ZIP integrity check failed")
            if json.loads(archive.read("assets/update-config.json"))!=config:raise ValueError("APK lacks the pinned release update configuration")
            script=archive.read("assets/cloud.js").decode("utf-8")
            expected_project="const defaultProject="+json.dumps(project) if project else "const defaultProject=''"
            if script.count(expected_project)!=1:raise ValueError("APK default project differs from the approved release configuration")
    return True

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for f in ("platform","build-tools","zxing","http-deps","keystore","reference-apk","out"):
        p.add_argument("--"+f,type=lambda s:Path(s).resolve(),required=True)
    p.add_argument("--version",required=True)
    p.add_argument("--version-code",type=int,required=True)
    p.add_argument("--commit",required=True)
    p.add_argument("--reference-version",required=True)
    p.add_argument("--reference-code",type=int,required=True)
    p.add_argument("--certificate-sha256",required=True)
    p.add_argument("--project-config",type=Path,help="Optional, explicitly reviewed shared public connection config only")
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    version_key(a.version)
    if a.version_code<=a.reference_code or not 1<=a.version_code<=2100000000:raise ValueError("Android version code must increase")
    if not re.fullmatch(r"[a-fA-F0-9]{64}",a.certificate_sha256):raise ValueError("Invalid certificate fingerprint")
    cert=a.certificate_sha256.lower()
    if read_output(["git","rev-parse","HEAD"]).strip()!=a.commit or read_output(["git","status","--porcelain"]):
        raise ValueError("Release worktree must match the reviewed clean commit")
    expected=(PACKAGE,a.version_code,a.version)
    if manifest_identity(ROOT/"android/AndroidManifest.xml")!=expected:raise ValueError("Source Android manifest differs from target release")
    config=valid_update_config(ROOT/"personal_memory/web/update-config.json",a.version)
    project=load_public_config(a.project_config) if a.project_config else None
    required=(a.keystore,a.reference_apk,a.platform/"android.jar",a.build_tools/"lib/apksigner.jar",
              a.build_tools/"aapt.exe",a.build_tools/"aapt2.exe",a.build_tools/"zipalign.exe",a.zxing)
    if not all(x.is_file() for x in required) or not a.http_deps.is_dir():raise ValueError("Required release inputs unavailable")
    verify_apk(a.reference_apk,a.build_tools,(PACKAGE,a.reference_code,a.reference_version),cert)
    if a.out.name!=f"Shiyi-{a.version}-Android.apk" or a.out.exists():raise ValueError("Use a new release APK output with the matching version")
    print("PASS original APK certificate, reviewed source, versionCode, update key, and build inputs.")
    if a.check:return
    if not sys.stdin.isatty():raise ValueError("Run from an interactive local console for hidden password input")
    with warnings.catch_warnings():
        warnings.simplefilter("error",getpass.GetPassWarning)
        password=getpass.getpass("Original Android keystore password (input hidden): ")
    if not password:raise ValueError("Signing cancelled")
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="shiyi-release-sign-",dir=a.out.parent) as folder:
        staged=Path(folder)/a.out.name
        env=dict(os.environ);env.pop("SHIYI_DEFAULT_PROJECT_FILE",None)
        env["SHIYI_STORE_PASSWORD"]=password;del password
        if a.project_config:env["SHIYI_DEFAULT_PROJECT_FILE"]=str(a.project_config.resolve())
        try:
            result=subprocess.run([sys.executable,"-X","utf8",str(ROOT/"tools/build_android.py"),
                "--platform",str(a.platform),"--build-tools",str(a.build_tools),"--http-deps",str(a.http_deps),
                "--zxing",str(a.zxing),"--keystore",str(a.keystore),"--out",str(staged)],
                cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        finally:
            env.pop("SHIYI_STORE_PASSWORD",None)
        if result.returncode:raise ValueError("Build/signing failed; no output retained. Check original password and build inputs.")
        verify_apk(staged,a.build_tools,expected,cert,config=config,project=project)
        staged.rename(a.out)
    print("Verified original signer, package/version, release configuration, and APK contents.")
    print("SHA-256:",sha256(a.out.read_bytes()).hexdigest())

if __name__=="__main__":main()
