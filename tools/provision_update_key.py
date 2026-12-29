"""Store a release-signing key in current Windows user DPAPI, never in the repo."""
import argparse
import base64
from getpass import getpass
import hashlib
import json
import os
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from personal_memory.updates import version_key

ROOT=Path(__file__).resolve().parents[1]

def outside_repo(path):
    path=Path(path).resolve()
    if path.is_relative_to(ROOT):
        raise ValueError("Private release material must be outside the repository")
    return path

def load_dpapi_key(path):
    import win32crypt
    raw=win32crypt.CryptUnprotectData(outside_repo(path).read_bytes(),None,None,None,1)[1]
    key=serialization.load_der_private_key(raw,password=None)
    if not isinstance(key,ec.EllipticCurvePrivateKey) or not isinstance(key.curve,ec.SECP256R1):
        raise ValueError("Expected P-256 update signing key")
    return key

def write_exclusive(path,data):
    path=outside_repo(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("xb") as f:
        f.write(data);f.flush();os.fsync(f.fileno())

def create_or_load(path):
    import win32crypt
    path=outside_repo(path)
    if path.exists():return load_dpapi_key(path)
    key=ec.generate_private_key(ec.SECP256R1())
    raw=key.private_bytes(serialization.Encoding.DER,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
    sealed=win32crypt.CryptProtectData(raw,"Shiyi update release signing key",None,None,None,1)
    try:write_exclusive(path,sealed)
    except FileExistsError:return load_dpapi_key(path)
    return load_dpapi_key(path)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version",required=True)
    p.add_argument("--key",type=Path,default=Path(os.environ.get("LOCALAPPDATA",Path.home()))/"ShiyiReleaseKeys"/"update-signing.dpapi")
    p.add_argument("--config",type=Path,default=ROOT/"personal_memory/web/update-config.json")
    p.add_argument("--backup-encrypted",type=Path,help="Optional encrypted PEM offline backup, with a separately chosen passphrase")
    args=p.parse_args()
    version_key(args.version)
    old=json.loads(args.config.read_text(encoding="utf-8"))
    if old.get("public_key_spki") and not args.key.exists():
        raise ValueError("Pinned public key exists but protected key file is missing; recover it rather than generating a replacement")
    key=create_or_load(args.key)
    public=key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
    encoded=base64.b64encode(public).decode()
    if old.get("public_key_spki") not in ("",encoded):
        raise ValueError("Protected release key does not match the existing app trust anchor")
    if args.backup_encrypted:
        passphrase=getpass("Choose a strong offline backup passphrase: ").encode()
        if len(passphrase)<16 or passphrase!=getpass("Repeat the offline backup passphrase: ").encode():
            raise ValueError("Use at least 16 matching bytes for the encrypted backup")
        encrypted=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.BestAvailableEncryption(passphrase))
        write_exclusive(args.backup_encrypted,encrypted)
    args.config.write_text(json.dumps({"version":args.version,"public_key_spki":encoded},separators=(",",":"))+"\n",encoding="utf-8")
    print("Pinned public SPKI SHA-256:",hashlib.sha256(public).hexdigest())

if __name__=="__main__":main()
