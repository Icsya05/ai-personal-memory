"""Pinned Android HTTPS transport dependencies. No credentials or external user data."""
from pathlib import Path
import hashlib
import json
import os
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

LOCK = Path(__file__).with_name("android_http_lock.json")

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def dependencies(cache):
    cache=Path(cache).resolve()
    cache.mkdir(parents=True,exist_ok=True)
    jars=[]
    asset=None
    compiler=None
    for row in json.loads(LOCK.read_text(encoding="utf-8-sig")):
        name,url,want=row["name"],row["url"],row["sha256"]
        if Path(name).name!=name or not url.startswith(("https://repo.maven.apache.org/maven2/","https://dl.google.com/dl/android/maven2/")):
            raise ValueError("Invalid pinned dependency source")
        path=cache/name
        if not path.is_file():
            fd,tmp_name=tempfile.mkstemp(prefix=".dependency-",dir=cache)
            tmp=Path(tmp_name)
            try:
                with os.fdopen(fd,"wb") as sink,urlopen(url,timeout=40) as response:
                    if response.geturl()!=url:raise ValueError("Unexpected Maven redirect")
                    remaining=32*1024*1024
                    while True:
                        block=response.read(64*1024)
                        if not block:break
                        remaining-=len(block)
                        if remaining<0:raise ValueError("Dependency exceeded limit")
                        sink.write(block)
                if sha(tmp)!=want:raise ValueError("Dependency checksum mismatch: "+name)
                os.replace(tmp,path)
            finally:
                if tmp.exists():tmp.unlink()
        if sha(path)!=want:raise ValueError("Dependency checksum mismatch: "+name)
        if row.get("role")=="compiler":
            compiler=path
        elif path.suffix==".aar":
            with ZipFile(path) as archive:
                jar=cache/(path.stem+".jar")
                jar.write_bytes(archive.read("classes.jar"))
                jars.append(jar)
                if name.startswith("okhttp-android-"):
                    asset=cache/"PublicSuffixDatabase.list"
                    asset.write_bytes(archive.read("assets/PublicSuffixDatabase.list"))
        else:jars.append(path)
    if asset is None or not asset.is_file():raise ValueError("Missing OkHttp Android public suffix asset")
    if compiler is None:raise ValueError('Missing pinned Kotlin-compatible D8/R8 compiler')
    return jars,asset,compiler
