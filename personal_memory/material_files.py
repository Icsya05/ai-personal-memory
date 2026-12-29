"""Local file-reference candidate; no automatic network or executable launch.
URL syntax checks are not a substitute for per-redirect DNS/IP and TLS checks.
Archive extraction only writes a freshly created local cache directory.
"""
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
import ipaddress
import os
import re
import stat
import tempfile
import unicodedata
import zipfile

_RESERVED={"CON","PRN","AUX","NUL","CLOCK$"}|{f"{prefix}{n}" for prefix in ("COM","LPT") for n in range(1,10)}

def validate_url(url):
    if not isinstance(url,str) or not 1<=len(url)<=1000 or re.search(r"[\x00-\x20\x7f\\]",url):
        raise ValueError("Invalid reference URL")
    try:
        u=urlsplit(url)
        if u.scheme.lower()!="https" or not u.hostname or u.username is not None or u.password is not None or u.port not in (None,443):
            raise ValueError("Use a direct HTTPS address without login information.")
        host=u.hostname.encode("idna").decode("ascii").lower().rstrip(".")
        try:
            if not ipaddress.ip_address(host).is_global:
                raise ValueError("Non-public IP address")
        except ValueError:
            # Numeric IP, including a blocked IP, must not be treated as a hostname.
            if re.fullmatch(r"[0-9a-f:.]+",host) and (":" in host or re.fullmatch(r"[0-9.]+",host)):
                raise ValueError("Invalid or non-public IP address")
            if "." not in host or host.endswith((".localhost",".local",".internal",".onion")):
                raise ValueError("Use a public hostname")
            if not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",part) for part in host.split(".")):
                raise ValueError("Invalid hostname")
        return url
    except (UnicodeError,ValueError) as e:
        raise ValueError("Unsupported reference URL") from e

def _safe_parts(name):
    if not name or len(name)>1024 or name.startswith("/") or "\\" in name or "\0" in name:
        raise ValueError("Unsafe archive path")
    raw=name.rstrip("/").split("/")
    if not raw or len(raw)>30:
        raise ValueError("Unsafe archive path depth")
    parts=[]
    for segment in raw:
        normalized=unicodedata.normalize("NFKC",segment)
        if (not normalized or normalized in (".","..") or normalized.endswith(("."," ")) or
            len(normalized)>200 or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]',normalized) or
            normalized.split(".")[0].upper() in _RESERVED):
            raise ValueError("Unsafe archive path component")
        parts.append(segment)
    return tuple(parts)

def _canonical(parts):
    return tuple(unicodedata.normalize("NFKC",s).casefold() for s in parts)

def safe_extract(archive,destination,*,max_total=512*1024*1024,max_files=1000,max_file=256*1024*1024):
    """Extract one ZIP level into a new directory. No archive member is executed."""
    out=Path(destination).absolute()
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    if not out.parent.is_dir():
        raise ValueError("Cache parent must already exist")
    with zipfile.ZipFile(archive,"r") as z:
        infos=z.infolist()
        if len(infos)>max_files:raise ValueError("Too many archive entries")
        entries=[];seen={};total=0
        for info in infos:
            parts=_safe_parts(info.filename)
            key=_canonical(parts); is_dir=info.is_dir()
            filetype=stat.S_IFMT(info.external_attr>>16)
            if filetype not in (0,stat.S_IFREG,stat.S_IFDIR) or (filetype==stat.S_IFDIR and not is_dir):
                raise ValueError("Archive contains a symbolic link or special entry")
            if info.flag_bits&1:raise ValueError("Encrypted archive requires a separate trusted extractor")
            if key in seen:raise ValueError("Conflicting archive paths")
            seen[key]=is_dir
            if info.file_size<0 or info.file_size>max_file:raise ValueError("Archive member too large")
            total+=info.file_size
            if total>max_total:raise ValueError("Archive expands beyond the local limit")
            entries.append((info,parts,is_dir))
        for key in seen:
            for i in range(1,len(key)):
                if key[:i] in seen and not seen[key[:i]]:
                    raise ValueError("Conflicting file and directory paths")
        with tempfile.TemporaryDirectory(prefix=".shiyi-extract-",dir=out.parent) as td:
            stage=Path(td)/"new"
            stage.mkdir()
            written=0
            for info,parts,is_dir in entries:
                target=stage.joinpath(*parts)
                if is_dir:
                    target.mkdir(parents=True,exist_ok=True)
                    continue
                target.parent.mkdir(parents=True,exist_ok=True)
                member_size=0
                with z.open(info,"r") as source,target.open("xb") as sink:
                    while True:
                        block=source.read(64*1024)
                        if not block:break
                        member_size+=len(block);written+=len(block)
                        if member_size>max_file or written>max_total or member_size>info.file_size:
                            raise ValueError("Archive expansion exceeded declared or configured size")
                        sink.write(block)
                if member_size!=info.file_size:raise ValueError("Archive member length mismatch")
            if out.exists() or out.is_symlink():raise FileExistsError(out)
            os.rename(stage,out)
    return out


# Candidate downloader for a user-requested explicit fetch. No background execution.
import hashlib
import http.client
import json
import socket
import ssl
import time
from urllib.parse import quote,urljoin

def _public_ip(raw):
    ip=ipaddress.ip_address(raw)
    if isinstance(ip,ipaddress.IPv6Address) and ip.ipv4_mapped:ip=ip.ipv4_mapped
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        raise ValueError("Download address must resolve to public IPs.")
    return str(ip)

def _resolve_host(host):
    return list(dict.fromkeys(x[4][0] for x in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)))

class _Response:
    def __init__(self,connection,response):
        self.connection=connection;self.response=response;self.status=response.status
    def getheader(self,name,default=None):return self.response.getheader(name,default)
    def read(self,n):return self.response.read(n)
    def close(self):
        try:self.response.close()
        finally:self.connection.close()

def _open_pinned(url,ip):
    u=urlsplit(url)
    host=u.hostname.encode("idna").decode("ascii").rstrip(".")
    context=ssl.create_default_context()
    class PinnedHTTPS(http.client.HTTPSConnection):
        def connect(self):
            raw=socket.create_connection((ip,443),timeout=self.timeout)
            try:self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
            except BaseException:
                raw.close();raise
    conn=PinnedHTTPS(host,port=443,timeout=15,context=context)
    path=quote(u.path or "/",safe="/%:@!$&'()*+,;=-._~")
    if u.query:path+="?"+quote(u.query,safe="/%:@!$&'()*+,;=-._~?[]")
    try:
        conn.request("GET",path,headers={"Accept":"*/*","Accept-Encoding":"identity","Connection":"close","User-Agent":"Shiyi-FileReference/1"})
        return _Response(conn,conn.getresponse())
    except BaseException:
        conn.close();raise

def _file_hash(path,max_bytes):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>max_bytes:raise ValueError("Invalid cached object")
    sha=hashlib.sha256();size=0
    with path.open("rb") as f:
        while True:
            chunk=f.read(64*1024)
            if not chunk:break
            size+=len(chunk)
            if size>max_bytes:raise ValueError("Cached object exceeds limit")
            sha.update(chunk)
    return sha.hexdigest()

def _atomic_json(path,value):
    fd,name=tempfile.mkstemp(prefix=".shiyi-ref-",dir=path.parent)
    tmp=Path(name)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(value,f,separators=(",",":"));f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp.exists():tmp.unlink()

def download_to_cache(url,cache_root,*,version="",expected_sha256=None,max_bytes=256*1024*1024,resolve=_resolve_host,opener=_open_pinned,force=False):
    """Explicit HTTPS fetch to local content-addressed storage.
    Every redirect is revalidated and DNS-pinned. No browser cookies, OAuth tokens
    or native account secrets are sent; only unauthenticated direct links are supported.
    Dependency injection is for isolated fixtures, not exposed in user settings.
    """
    url=validate_url(url)
    if not isinstance(version,str) or len(version)>80 or type(max_bytes) is not int or not 1<=max_bytes<=1024*1024*1024:raise ValueError("Invalid cache limits")
    if expected_sha256 is not None:
        if not isinstance(expected_sha256,str) or not re.fullmatch(r"[0-9a-fA-F]{64}",expected_sha256):raise ValueError("Invalid SHA-256")
        expected_sha256=expected_sha256.lower()
    root=Path(cache_root).absolute()
    if root.is_symlink() or not root.is_dir():raise ValueError("Cache root must be a controlled local directory")
    objects,refs=root/"objects",root/"refs"
    for child in (objects,refs):
        if child.is_symlink():raise ValueError("Unexpected cache symlink")
        child.mkdir(exist_ok=True)
        if not child.is_dir():raise ValueError("Invalid cache directory")
    key=hashlib.sha256(json.dumps([url,version,expected_sha256],ensure_ascii=False).encode("utf-8")).hexdigest()
    ref=refs/(key+".json")
    if not force:
        try:
            if ref.is_symlink() or ref.stat().st_size>2048:raise ValueError("Invalid cache metadata")
            old=json.loads(ref.read_text(encoding="utf-8"))
            digest=old["sha256"]
            if not re.fullmatch(r"[a-f0-9]{64}",digest) or (expected_sha256 and digest!=expected_sha256):raise ValueError("Invalid cached digest")
            cached=objects/digest
            if _file_hash(cached,max_bytes)==digest:return cached
        except (OSError,ValueError,KeyError,TypeError):pass
    target=url
    start=time.monotonic()
    for redirects in range(4):
        if time.monotonic()-start>120:raise ValueError("Download timed out")
        host=urlsplit(target).hostname.encode("idna").decode("ascii").rstrip(".")
        ips=resolve(host)
        if not ips:raise ValueError("Unable to resolve download host")
        # Reject mixed public/private responses rather than choosing a public entry.
        vetted=[_public_ip(ip) for ip in ips]
        response=opener(target,vetted[0])
        try:
            if response.status in (301,302,303,307,308):
                location=response.getheader("Location")
                if redirects>=3 or not location:raise ValueError("Too many download redirects")
                target=validate_url(urljoin(target,location));continue
            if response.status!=200:raise ValueError("The download site did not return a file")
            if response.getheader("Content-Encoding","identity").lower() not in ("","identity"):raise ValueError("Unsupported encoded response")
            length=response.getheader("Content-Length")
            if length is not None and (not re.fullmatch(r"\d{1,12}",length) or int(length)>max_bytes):raise ValueError("File exceeds the local download limit")
            sha=hashlib.sha256();size=0
            fd,name=tempfile.mkstemp(prefix=".shiyi-download-",dir=objects)
            tmp=Path(name)
            try:
                with os.fdopen(fd,"wb") as f:
                    while True:
                        if time.monotonic()-start>120:raise ValueError("Download timed out")
                        chunk=response.read(min(64*1024,max_bytes-size+1))
                        if not chunk:break
                        size+=len(chunk)
                        if size>max_bytes:raise ValueError("File exceeds the local download limit")
                        sha.update(chunk);f.write(chunk)
                    if length is not None and size!=int(length):raise ValueError("Incomplete download")
                    f.flush();os.fsync(f.fileno())
                digest=sha.hexdigest()
                if expected_sha256 and digest!=expected_sha256:raise ValueError("SHA-256 verification failed")
                final=objects/digest
                try:reuse=_file_hash(final,max_bytes)==digest
                except (OSError,ValueError):reuse=False
                if not reuse:
                    if final.is_symlink():raise ValueError("Unexpected cached object link")
                    os.replace(tmp,final)
                _atomic_json(ref,{"sha256":digest,"bytes":size})
                return final
            finally:
                if tmp.exists():tmp.unlink()
        finally:response.close()
    raise ValueError("Too many redirects")

# Display and extraction of an already verified content-addressed cache object.
import shutil
from pathlib import PurePosixPath
from uuid import uuid4

_FILE_SUFFIXES={".pdf",".txt",".md",".zip",".docx",".xlsx",".pptx",".epub",".csv",".png",".jpg",".jpeg",".webp",".rar",".7z",".gz",".tar"}

def file_version_and_hash(edition):
    if not isinstance(edition,str) or len(edition)>80:raise ValueError("资料版本格式无效")
    match=re.search(r"(?:^|\s)sha256:([0-9a-fA-F]{64})$",edition,re.I)
    if not match and "sha256:" in edition.lower():raise ValueError("SHA-256 应为64位十六进制")
    return (edition[:match.start()].strip() if match else edition), (match.group(1).lower() if match else None)

def _local_dir(root,name):
    p=root/name
    if p.is_symlink():raise ValueError("Unexpected cache link")
    p.mkdir(exist_ok=True)
    if not p.is_dir():raise ValueError("Invalid local cache")
    return p

def visible_file(root,obj,title,url):
    root=Path(root).absolute();obj=Path(obj)
    digest=obj.name
    if not re.fullmatch(r"[a-f0-9]{64}",digest) or obj.parent.resolve()!= (root/"objects").resolve() or _file_hash(obj,1024*1024*1024)!=digest:
        raise ValueError("Local cached file failed integrity check")
    destdir=_local_dir(root,"files")
    ext=PurePosixPath(urlsplit(url).path).suffix.lower()
    title_ext=Path(title).suffix.lower()
    if ext not in _FILE_SUFFIXES:ext=title_ext if title_ext in _FILE_SUFFIXES else ".bin"
    base=title[:-len(title_ext)] if title_ext else title
    base=re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+',"_",base).strip(" .")[:64] or "资料"
    if base.split(".")[0].upper() in _RESERVED:base="资料-"+base
    target=destdir/(digest[:16]+"-"+base+ext)
    if target.exists() or target.is_symlink():
        try:
            if _file_hash(target,1024*1024*1024)==digest:return target
        except (OSError,ValueError):pass
        target=destdir/(digest[:16]+"-"+uuid4().hex[:8]+"-"+base+ext)
    # Stage a new display copy, verify again, and never open/execute the file.
    fd,name=tempfile.mkstemp(prefix=".shiyi-visible-",dir=destdir)
    tmp=Path(name)
    try:
        with os.fdopen(fd,"wb") as out,obj.open("rb") as src:shutil.copyfileobj(src,out,64*1024)
        if _file_hash(tmp,1024*1024*1024)!=digest:
            raise ValueError("Display copy failed integrity check")
        for attempt in range(3):
            try:
                if os.name=='nt':os.rename(tmp,target)  # Windows rename fails if destination exists.
                else:os.link(tmp,target)
                return target
            except FileExistsError:
                target=destdir/(digest[:16]+"-"+uuid4().hex[:8]+"-"+base+ext)
        raise ValueError("Unable to create a new local file")
    finally:
        if tmp.exists():tmp.unlink()

def extracted_folder(root,obj):
    root=Path(root).absolute();obj=Path(obj)
    digest=obj.name
    if not re.fullmatch(r"[a-f0-9]{64}",digest) or obj.parent.resolve()!=(root/"objects").resolve() or _file_hash(obj,1024*1024*1024)!=digest:
        raise ValueError("Local cached file failed integrity check")
    if not zipfile.is_zipfile(obj):raise ValueError("不是可解压的 ZIP 文件")
    parent=_local_dir(root,"unpacked")
    out=parent/digest
    if out.is_symlink():raise ValueError("Unexpected extraction link")
    if out.is_dir():return out
    return safe_extract(obj,out)
