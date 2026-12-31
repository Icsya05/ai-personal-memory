"""Native release manifest verification. No network or installation at import time."""
from base64 import b64decode, b64encode
from dataclasses import dataclass
import json
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

REPO = "Icsya05/ai-personal-memory"
MAX_MANIFEST = 32 * 1024
MAX_ASSET = 512 * 1024 * 1024
VERSION_RE = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})(?:-preview\.([1-9][0-9]{0,5}))?")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,100}(?:\.[A-Za-z0-9_-]{1,32})*")

@dataclass(frozen=True)
class ReleaseAsset:
    version: str
    tag: str
    name: str
    size: int
    sha256: str
    version_code: int = 0

def version_key(version):
    match = VERSION_RE.fullmatch(version) if isinstance(version,str) else None
    if not match:
        raise ValueError("invalid release version")
    a,b,c,p = match.groups()
    return (int(a),int(b),int(c),p is None,int(p or 0))

def _unique_object(pairs):
    result = {}
    for k,v in pairs:
        if k in result:
            raise ValueError("duplicate manifest field")
        result[k] = v
    return result

def _decode_json(raw):
    return json.loads(raw, object_pairs_hook=_unique_object)

def verify_manifest(envelope, public_key_der, current, platform, android_code=0):
    """Verify exact signed content and return the single validated platform asset."""
    if not isinstance(envelope, bytes) or not 0 < len(envelope) <= MAX_MANIFEST:
        raise ValueError("invalid manifest length")
    if platform not in ("windows","android"):
        raise ValueError("unknown update platform")
    try:
        blob = _decode_json(envelope)
        if type(blob) is not dict or set(blob) != {"payload","signature"}:
            raise ValueError("invalid signature envelope")
        payload = b64decode(blob["payload"], validate=True)
        signature = b64decode(blob["signature"], validate=True)
        key = serialization.load_der_public_key(public_key_der)
        if not isinstance(key,ec.EllipticCurvePublicKey) or not isinstance(key.curve,ec.SECP256R1):
            raise ValueError("invalid update trust key")
        key.verify(signature,payload,ec.ECDSA(hashes.SHA256()))
        manifest = _decode_json(payload)
        if type(manifest) is not dict or set(manifest) != {"schema","repo","version","tag","assets"}:
            raise ValueError("invalid manifest fields")
        if type(manifest["schema"]) is not int or manifest["schema"] != 1 or manifest["repo"] != REPO:
            raise ValueError("wrong update repository or schema")
        version = manifest["version"]
        before, after = version_key(current), version_key(version)
        if after <= before or (before[3] and not after[3]) or manifest["tag"] != "v"+version:
            raise ValueError("release not eligible")
        assets = manifest["assets"]
        if type(assets) is not dict or not set(assets).issubset({"windows","android"}):
            raise ValueError("wrong assets")
        asset = assets[platform]
        if type(asset) is not dict or set(asset) != ({"name","bytes","sha256","version_code"} if platform=="android" else {"name","bytes","sha256"}):
            raise ValueError("invalid asset fields")
        name, size, digest = asset["name"],asset["bytes"],asset["sha256"]
        suffix = ".apk" if platform=="android" else ".exe"
        if not isinstance(name,str) or len(name)>128 or not NAME_RE.fullmatch(name) or not name.endswith(suffix):
            raise ValueError("invalid artifact name")
        if type(size) is not int or not 0 < size <= MAX_ASSET:
            raise ValueError("invalid artifact size")
        if not isinstance(digest,str) or not re.fullmatch(r"[a-f0-9]{64}",digest):
            raise ValueError("invalid artifact digest")
        code = asset.get("version_code",0)
        if platform=="android" and (type(code) is not int or not android_code < code <= 2100000000):
            raise ValueError("Android version code must increase")
        return ReleaseAsset(version,manifest["tag"],name,size,digest,code)
    except (KeyError,TypeError,UnicodeError,InvalidSignature,ValueError) as error:
        raise ValueError("untrusted or ineligible release manifest") from error

def sign_manifest(manifest, key):
    """Release-tool entry point; a private key is supplied separately from source."""
    if not isinstance(key,ec.EllipticCurvePrivateKey) or not isinstance(key.curve,ec.SECP256R1):
        raise ValueError("release signing key must be P-256")
    payload=json.dumps(manifest,separators=(",",":"),ensure_ascii=True).encode()
    signature=key.sign(payload,ec.ECDSA(hashes.SHA256()))
    return json.dumps({"payload":b64encode(payload).decode(),"signature":b64encode(signature).decode()},separators=(",",":")).encode()

# Discovery and download are limited to this known public repository and GitHub CDN.
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from pathlib import Path
from hashlib import sha256
import os
import tempfile
import time

MANIFEST_NAME = "shiyi-update.json"
RELEASES_API = "https://api.github.com/repos/"+REPO+"/releases?per_page=30"
CDN_HOSTS = {"release-assets.githubusercontent.com","objects.githubusercontent.com"}

def release_url(tag, name):
    if not isinstance(tag,str) or not tag.startswith("v"):
        raise ValueError("invalid tag")
    version_key(tag[1:])
    if not isinstance(name,str) or len(name)>128 or not NAME_RE.fullmatch(name):
        raise ValueError("invalid asset name")
    return "https://github.com/"+REPO+"/releases/download/"+tag+"/"+name

def trusted_download_url(url):
    try:
        p=urlsplit(url)
        if p.scheme!="https" or p.username is not None or p.password is not None or p.port not in (None,443) or p.fragment:
            return False
        if p.hostname in CDN_HOSTS:
            return bool(p.path.startswith("/") and not p.path.startswith("//"))
        prefix="/"+REPO+"/releases/download/"
        if p.hostname!="github.com" or p.query or not p.path.startswith(prefix):
            return False
        tag,name=p.path[len(prefix):].split("/")
        return release_url(tag,name)==url
    except (ValueError,TypeError):
        return False

class _TrustedRedirect(HTTPRedirectHandler):
    max_redirections=4
    max_repeats=1
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not trusted_download_url(newurl):
            raise ValueError("untrusted GitHub redirect")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def _open(url):
    if url!=RELEASES_API and not trusted_download_url(url):
        raise ValueError("untrusted GitHub download")
    req=Request(url,headers={"User-Agent":"Shiyi-Updater/1","Accept":"application/vnd.github+json" if url==RELEASES_API else "application/octet-stream","Accept-Encoding":"identity"})
    return build_opener(_TrustedRedirect()).open(req,timeout=30)

def _bounded_read(response, limit):
    blob=response.read(limit+1)
    if len(blob)>limit:
        raise ValueError("GitHub response exceeds limit")
    return blob

def discover_update(public_key_der,current,platform,android_code=0,opener=_open):
    if not public_key_der:
        raise ValueError("update trust key has not been configured")
    with opener(RELEASES_API) as response:
        entries=_decode_json(_bounded_read(response,1024*1024))
    if not isinstance(entries,list):
        raise ValueError("invalid GitHub release response")
    eligible=[]
    before=version_key(current)
    for item in entries[:30]:
        try:
            tag=item["tag_name"]
            after=version_key(tag[1:]) if tag.startswith("v") else None
            if item["draft"] or after is None or after<=before or (before[3] and not after[3]) or bool(item["prerelease"])==after[3]:
                continue
            if not any(a.get("name")==MANIFEST_NAME and a.get("browser_download_url")==release_url(tag,MANIFEST_NAME) for a in item["assets"]):
                continue
            eligible.append((after,tag))
        except (KeyError,TypeError,AttributeError,ValueError):
            continue
    if not eligible:
        return None
    # Do not silently fall back to an older release when the newest signed candidate fails authentication.
    _,tag=max(eligible)
    with opener(release_url(tag,MANIFEST_NAME)) as response:
        manifest=_bounded_read(response,MAX_MANIFEST)
    asset=verify_manifest(manifest,public_key_der,current,platform,android_code)
    if asset.tag!=tag:
        raise ValueError("manifest tag does not match discovered release")
    return asset

def save_verified(response,asset,directory):
    """Only return unique verified package; remove failed partial downloads."""
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    fd,partial=tempfile.mkstemp(prefix="shiyi-update-",suffix=".partial",dir=directory)
    partial=Path(partial)
    complete=partial.with_suffix(Path(asset.name).suffix)
    digest=sha256()
    total=0
    deadline=time.monotonic()+900
    try:
        with os.fdopen(fd,"wb") as out:
            while True:
                if time.monotonic()>deadline:
                    raise ValueError("update download timed out")
                block=response.read(min(128*1024,asset.size-total+1))
                if not block:
                    break
                total+=len(block)
                if total>asset.size:
                    raise ValueError("update package exceeds signed size")
                digest.update(block)
                out.write(block)
        if total!=asset.size or digest.hexdigest()!=asset.sha256:
            raise ValueError("update package differs from signed manifest")
        # Exclusive complete filename resides alongside an unpredictable temporary name.
        if complete.exists():
            raise ValueError("update destination already exists")
        partial.rename(complete)
        return complete
    finally:
        partial.unlink(missing_ok=True)

def download_update(asset,directory,opener=_open):
    with opener(release_url(asset.tag,asset.name)) as response:
        return save_verified(response,asset,directory)

class UpdateService:
    """Per-launch owner-only state with serial check/install actions."""
    def __init__(self,config,directory):
        from threading import Lock
        self.directory=Path(directory)
        self.lock=Lock()
        self.pending=None
        self.current="unknown"
        self.public=b""
        try:
            data=_decode_json(Path(config).read_bytes())
            self.current=data["version"]
            version_key(self.current)
            raw=b64decode(data["public_key_spki"],validate=True)
            key=serialization.load_der_public_key(raw)
            if isinstance(key,ec.EllipticCurvePublicKey) and isinstance(key.curve,ec.SECP256R1):
                self.public=raw
        except (ValueError,TypeError,KeyError,OSError):
            pass

    def info(self):
        asset=self.pending
        dismissed=None
        try:
            marker=self.directory/"dismissed-version.txt"
            if marker.stat().st_size<=128:
                dismissed=marker.read_text(encoding="ascii").strip()
        except (OSError,UnicodeError):
            pass
        return {"current":self.current,"enabled":bool(self.public),
                "available":asset.version if asset else None,
                "size":asset.size if asset else 0,
                "notice":bool(self.public and asset and asset.version!=dismissed)}

    def dismiss(self):
        # Store only the verified release version, never arbitrary client input.
        from .backup import write_file
        self.directory.mkdir(parents=True,exist_ok=True)
        write_file(self.directory/"dismissed-version.txt",self.pending.version.encode("ascii"))
        return self.info()

    def dispatch(self,verb,path,data):
        from .store import Problem
        if verb=="GET" and path=="/update/info" and not data:
            return self.info()
        if verb!="POST" or path not in ("/update/check","/update/install","/update/dismiss"):
            raise Problem(404,"Update action not found")
        if (path=="/update/check" and data) or (path in ("/update/install","/update/dismiss") and (set(data)!={"version"} or not isinstance(data["version"],str))):
            raise Problem(400,"Invalid update action")
        if not self.public:
            raise Problem(503,"Current build has no update signing key")
        if not self.lock.acquire(blocking=False):
            raise Problem(409,"An update operation is already running")
        try:
            if path=="/update/check":
                self.pending=None
                self.pending=discover_update(self.public,self.current,"windows")
                return self.info()
            if not self.pending or data["version"]!=self.pending.version:
                raise Problem(409,"Check and confirm the new version first")
            if path=="/update/dismiss":
                return self.dismiss()
            if os.name!="nt":
                raise Problem(503,"Windows installation requires Windows")
            import subprocess
            package=download_update(self.pending,self.directory)
            subprocess.Popen([str(package)],cwd=str(package.parent),shell=False)
            return {"launched":True,"version":self.pending.version}
        except (OSError,ValueError) as error:
            raise Problem(503,"Update unavailable or verification failed; the installed version is unchanged") from error
        finally:
            self.lock.release()
