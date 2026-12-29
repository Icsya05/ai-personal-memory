"""Compile the actual Android update verifier and test Python-to-Java signing on synthetic data."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib,json,os,subprocess
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from personal_memory.updates import sign_manifest,REPO
from tools.android_http_deps import dependencies

root=Path(__file__).resolve().parents[1]
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--android-jar",type=Path,required=True)
    p.add_argument("--json-jar",type=Path,required=True)
    p.add_argument("--zxing",type=Path,required=True)
    p.add_argument("--http-deps",type=Path,default=Path.home()/".cache/memory-build/android-http-deps")
    a=p.parse_args()
    with TemporaryDirectory(prefix="shiyi-update-check-") as folder:
        f=Path(folder)
        key=ec.generate_private_key(ec.SECP256R1())
        pub=f/"key.der";pub.write_bytes(key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo))
        payload=dict(schema=1,repo=REPO,version="0.7.0-preview.9",tag="v0.7.0-preview.9",assets={"android":dict(name="Shiyi.apk",bytes=3,version_code=13,sha256=hashlib.sha256(b"apk").hexdigest())})
        good=f/"good.json";good.write_bytes(sign_manifest(payload,key))
        outer=json.loads(good.read_bytes());outer["payload"]="e30="
        bad=f/"bad.json";bad.write_text(json.dumps(outer),encoding="utf-8")
        jars,_,_=dependencies(a.http_deps)
        cp=os.pathsep.join(map(str,(a.json_jar,a.android_jar,a.zxing,*jars)))
        sources=sorted((root/"android/src").rglob("*.java"))
        subprocess.run(["javac","-encoding","UTF-8","-cp",cp,"-d",str(f),*map(str,sources),str(root/"android/UpdateAcceptance.java")],check=True)
        subprocess.run(["java","-cp",os.pathsep.join((str(f),cp)),"app.shiyi.memory.UpdateAcceptance",str(pub),str(good),str(bad)],check=True)
if __name__=="__main__":main()
