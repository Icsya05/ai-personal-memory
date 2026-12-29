"""Sign final GitHub release metadata using an independently stored P-256 key."""
import argparse
from getpass import getpass
from hashlib import sha256
from pathlib import Path
import base64
import json

from cryptography.hazmat.primitives import serialization
from personal_memory.updates import REPO, MAX_ASSET, sign_manifest, version_key, verify_manifest


def asset(path,code=None):
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_ASSET:
        raise ValueError("artifact missing or too large")
    with path.open("rb") as src:
        digest=sha256()
        while block:=src.read(1024*1024):digest.update(block)
    result={"name":path.name,"bytes":path.stat().st_size,"sha256":digest.hexdigest()}
    if code is not None:result["version_code"]=code
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version",required=True)
    p.add_argument("--windows",type=Path,required=True)
    p.add_argument("--android",type=Path,required=True)
    p.add_argument("--portable",type=Path,required=True)
    p.add_argument("--build-tools",type=Path,required=True)
    p.add_argument("--certificate-sha256",required=True)
    p.add_argument("--project-config",type=Path)
    p.add_argument("--android-version-code",type=int,required=True)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--encrypted-key",type=Path)
    group.add_argument("--dpapi-key",type=Path)
    p.add_argument("--config",type=Path,default=Path("personal_memory/web/update-config.json"))
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    if args.out.name!="shiyi-update.json" or args.out.exists() or not (args.encrypted_key or args.dpapi_key).is_file():
        p.error("use a new shiyi-update.json and an external encrypted signing key")
    from tools.sign_android_interactive import load_public_config,valid_update_config,verify_apk
    from tools.check_release_artifacts import verify_windows_bundle,verify_windows_setup
    import re
    if not re.fullmatch(r"[a-fA-F0-9]{64}",args.certificate_sha256):
        raise ValueError("Invalid original Android certificate fingerprint")
    config=valid_update_config(args.config,args.version)
    project=load_public_config(args.project_config) if args.project_config else None
    verify_windows_bundle(args.portable,config,project)
    verify_windows_setup(args.windows,args.portable,args.version)
    verify_apk(args.android,args.build_tools,("app.shiyi.memory",args.android_version_code,args.version),
               args.certificate_sha256.lower(),config=config,project=project)
    print("PASS release versions, original APK signer, exact embedded portable and reviewed configuration.")
    if args.dpapi_key:
        from tools.provision_update_key import load_dpapi_key
        key=load_dpapi_key(args.dpapi_key)
    else:
        from tools.provision_update_key import outside_repo
        key=serialization.load_pem_private_key(outside_repo(args.encrypted_key).read_bytes(),getpass("Release key passphrase: ").encode())
    pub=key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
    if config.get("version")!=args.version or config.get("public_key_spki")!=base64.b64encode(pub).decode():
        raise ValueError("Signing key or target version differs from the pinned build configuration")
    if not 1 <= args.android_version_code <= 2100000000:
        raise ValueError("Invalid Android versionCode")
    v=version_key(args.version)
    manifest={"schema":1,"repo":REPO,"version":args.version,"tag":"v"+args.version,"assets":{
        "windows":asset(args.windows),"android":asset(args.android,args.android_version_code)}}
    signed=sign_manifest(manifest,key)
    # Verify both platform entries before creating the release asset.
    if v[2]>0:previous=f"{v[0]}.{v[1]}.{v[2]-1}-preview.1"
    elif v[1]>0:previous=f"{v[0]}.{v[1]-1}.0-preview.1"
    elif v[0]>0:previous=f"{v[0]-1}.0.0-preview.1"
    else:raise ValueError("release version too small")
    for platform in ("windows","android"):
        verify_manifest(signed,pub,previous,platform,args.android_version_code-1)
    with args.out.open("xb") as out:out.write(signed)
    # Public information only. Match it against the separately pinned build trust configuration.
    print("Public SPKI (Base64):",base64.b64encode(pub).decode())
    print("Manifest:",args.out.name)

if __name__=="__main__":
    main()
