"""Read release artifacts without executing the installer or using private key material."""
import argparse
import json
import os
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from tools.sign_android_interactive import load_public_config, valid_update_config, verify_apk

ROOT=Path(__file__).resolve().parents[1]
PREFIX="PersonalMemory/_internal/personal_memory/web/"

def file_digest(path):
    h=sha256()
    with Path(path).open("rb") as f:
        while block:=f.read(1024*1024):h.update(block)
    return h.hexdigest()

def verify_windows_setup(setup,bundle,version):
    compiler=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with TemporaryDirectory(prefix="shiyi-inspect-setup-") as folder:
        reader=Path(folder)/"verify.exe"
        subprocess.run([str(compiler),"/nologo","/target:exe","/platform:x64",f"/out:{reader}",str(ROOT/"tools/VerifySetup.cs")],check=True)
        check=subprocess.run([str(reader),str(Path(setup).resolve()),version,file_digest(bundle)],timeout=60)
    if check.returncode:raise ValueError("Setup executable version, embedded portable ZIP digest, or stable launcher mismatch")
    return True

def verify_windows_bundle(path,config,project=None):
    with ZipFile(path) as archive:
        if archive.testzip() is not None:raise ValueError("Windows portable ZIP integrity check failed")
        if json.loads(archive.read(PREFIX+"update-config.json"))!=config:
            raise ValueError("Windows portable lacks the pinned release update configuration")
        script=archive.read(PREFIX+"cloud.js").decode("utf-8")
        expected="const defaultProject="+json.dumps(project) if project else "const defaultProject=''"
        if script.count(expected)!=1:raise ValueError("Windows default project differs from reviewed client config")
        for name in archive.namelist():
            parts=Path(name).parts
            if not parts or parts[0]!="PersonalMemory" or ".." in parts or Path(name).is_absolute():
                raise ValueError("Unexpected ZIP path")
            extension=Path(name).suffix.lower()
            if name=="PersonalMemory/_internal/certifi/cacert.pem":
                if b"PRIVATE KEY" in archive.read(name):raise ValueError("Unexpected private key in CA bundle")
                continue
            if name=="PersonalMemory/_internal/codex-rejected-cas.pem":
                # The frozen SSL runtime needs this public OpenSSL trust-policy
                # certificate. Accept only the exact policy shipped by the
                # build's Python runtime, never arbitrary PEM files.
                import ssl
                policy=Path(ssl.__file__).with_name("codex-rejected-cas.pem")
                contents=archive.read(name)
                if not policy.is_file() or contents!=policy.read_bytes() or b"PRIVATE KEY" in contents or b"BEGIN TRUSTED CERTIFICATE" not in contents:
                    raise ValueError("Unexpected SSL policy certificate")
                continue
            if extension in (".sqlite",".sqlite3",".db",".env",".jks",".pfx",".p12",".pem",".key",".keystore",".dpapi") or Path(name).name.lower() in (".env","clients.json"):
                raise ValueError("Unexpected private file in portable release")
    return True

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for field in ("windows","portable","android","build-tools"):
        p.add_argument("--"+field,type=Path,required=True)
    p.add_argument("--version",required=True)
    p.add_argument("--version-code",type=int,required=True)
    p.add_argument("--certificate-sha256",required=True)
    p.add_argument("--project-config",type=Path)
    args=p.parse_args()
    config=valid_update_config(ROOT/"personal_memory/web/update-config.json",args.version)
    project=load_public_config(args.project_config) if args.project_config else None
    verify_windows_bundle(args.portable,config,project)
    verify_windows_setup(args.windows,args.portable,args.version)
    verify_apk(args.android,args.build_tools,("app.shiyi.memory",args.version_code,args.version),args.certificate_sha256.lower(),config=config,project=project)
    print("PASS exact portable/installer/APK versions, bundled portable SHA, original Android signer, common reviewed update config and public project.")
    for artifact in (args.windows,args.portable,args.android):
        print(artifact.name,file_digest(artifact))
if __name__=="__main__":main()
