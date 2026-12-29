"""Build the per-user Windows installer from a release portable ZIP."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def build(bundle, output, version):
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-preview\.\d+)?", version):
        raise ValueError("Expected a release version such as 0.7.0-preview.8")
    if output.exists():
        raise FileExistsError(output)
    with ZipFile(bundle) as archive:
        required = {"PersonalMemory/拾忆.exe", "PersonalMemory/MemoryMCP.exe",
                    "PersonalMemory/_internal/personal_memory/web/index.html"}
        if not required.issubset(archive.namelist()) or archive.testzip():
            raise ValueError("Expected a valid Shiyi Windows portable ZIP")
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    compiler = (Path(os.environ["SystemRoot"]) /
                "Microsoft.NET/Framework64/v4.0.30319/csc.exe")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="shiyi-setup-", dir=output.parent) as directory:
        stage = Path(directory)
        info = stage / "BuildInfo.cs"
        info.write_text(
            "using System.Reflection;\n"
            '[assembly: AssemblyInformationalVersion("' + version + '")]\n'
            "static class BuildInfo {\n"
            '    public const string Version = "' + version + '";\n'
            '    public const string BundleSha256 = "' + digest + '";\n'
            "}\n", encoding="utf-8",
        )
        launcher = stage / "MemoryMCP.exe"
        subprocess.run([str(compiler), "/nologo", "/target:exe", "/platform:x64", "/optimize+",
                        "/codepage:65001", f"/out:{launcher}", str(ROOT / "tools/McpLauncher.cs"),
                        str(ROOT / "tools/ReleaseVersion.cs")], check=True)
        target = stage / "Setup.exe"
        subprocess.run([
            str(compiler), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
            "/codepage:65001", "/reference:System.IO.Compression.dll",
            "/reference:System.IO.Compression.FileSystem.dll",
            "/reference:System.Windows.Forms.dll", "/reference:Microsoft.CSharp.dll",
            f"/out:{target}", f"/resource:{bundle},Bundle", f"/resource:{launcher},McpLauncher",
            str(ROOT / "tools/Setup.cs"), str(ROOT / "tools/ReleaseVersion.cs"), str(info),
        ], check=True)
        target.replace(output)
    print("Embedded portable SHA-256:", digest)
    print("Installer SHA-256:", hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    build(args.bundle.resolve(), args.output.resolve(), args.version)
