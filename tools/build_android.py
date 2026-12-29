"""Build without Gradle using JDK 17 and Android SDK 35. Keep the signing keystore private."""
import argparse
import shutil
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1] / "android"


def build(args, work):
    sdk, bt = args.platform / "android.jar", args.build_tools
    if hashlib.sha256(args.zxing.read_bytes()).hexdigest() != "8d8064c1636fdaef7189dd9055c7d59950a8940a12f2293956446ec3c109fd82":
        raise ValueError("Expected com.google.zxing:core:3.5.3")
    def run(*cmd):
        subprocess.run([str(c) for c in cmd], cwd=work, check=True)
    classes = work / "classes"
    classes.mkdir()
    run("javac","-encoding","UTF-8","-source","8","-target","8","-bootclasspath",
        os.pathsep.join(map(str,(sdk,bt / "core-lambda-stubs.jar"))),"-cp",args.zxing,"-d",classes,
        *sorted((root / "src").rglob("*.java")))
    run("jar","cf","app.jar","-C",classes,".")
    run("java","-cp",bt/"lib/d8.jar","com.android.tools.r8.D8","--min-api","26","--lib",sdk,
        "--release","--output",work,"app.jar",args.zxing)
    run(bt/"aapt2","compile","--dir",root/"res","-o","res.zip")
    shutil.copytree(root/"assets",work/"assets")
    for name in ("cloud.js","cloud.css","methods.json","transfer.json","update.js","update-config.json"):
        shutil.copyfile(root.parent/"personal_memory"/"web"/name,work/"assets"/name)
    project_file = os.environ.get("SHIYI_DEFAULT_PROJECT_FILE")
    if project_file:
        if __package__:
            from .build_project_defaults import cloud_script
        else:
            from build_project_defaults import cloud_script
        asset = work / "assets" / "cloud.js"
        asset.write_bytes(cloud_script(asset.read_bytes(), project_file))
    run(bt/"aapt2","link","-I",sdk,"--manifest",root/"AndroidManifest.xml","-A",work/"assets",
        "-o","app.apk","res.zip")
    with ZipFile(work/"app.apk","a",compression=ZIP_DEFLATED) as apk:
        apk.write(work/"classes.dex","classes.dex")
    run(bt/"zipalign","-f","4","app.apk","aligned.apk")
    signer = ("java","-jar",bt/"lib/apksigner.jar")
    run(*signer,"sign","--ks",args.keystore,"--ks-pass","env:SHIYI_STORE_PASSWORD",
        "--out",args.out,"aligned.apk")
    run(*signer,"verify","--verbose","--print-certs",args.out)
    run(bt/"aapt","dump","badging",args.out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("platform","build-tools","zxing","keystore","out"):
        parser.add_argument("--"+field,type=lambda s:Path(s).resolve(),required=True)
    with tempfile.TemporaryDirectory() as temp:
        build(parser.parse_args(),Path(temp))
