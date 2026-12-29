"""Exercise the real Windows setup and stable stdio bridge inside an isolated directory."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from tools.build_windows_installer import build

def main():
    compiler=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with TemporaryDirectory(prefix="shiyi-stable-mcp-") as folder:
        root=Path(folder);sandbox=root/"test-install";sandbox.mkdir()
        app=sandbox/"PersonalMemory";app.mkdir();(app/"memory.sqlite3").write_bytes(b"synthetic owner data")
        def install(version, label):
            src=root/"Echo.cs";src.write_text('using System; class Echo { static void Main(string[] a){Console.WriteLine("'+label+'");Console.WriteLine(a[0]);Console.WriteLine(Environment.GetEnvironmentVariable("MEMORY_TOKEN"));Console.WriteLine(Console.ReadLine());Console.Error.WriteLine("fixture stderr");}}',encoding="utf-8")
            exe=root/("echo-"+version+".exe")
            subprocess.run([str(compiler),"/nologo","/target:exe",f"/out:{exe}",str(src)],check=True)
            bundle=root/(version+".zip")
            with ZipFile(bundle,"w") as z:
                z.writestr("PersonalMemory/拾忆.exe",b"synthetic app")
                z.write(exe,"PersonalMemory/MemoryMCP.exe")
                z.writestr("PersonalMemory/_internal/personal_memory/web/index.html","synthetic")
            setup=root/(version+"-setup.exe");build(bundle,setup,version)
            return subprocess.run([str(setup),"/silent","/test-root",str(sandbox)],timeout=45).returncode
        base=sandbox/"Programs/Shiyi";bridge=base/"MemoryMCP.exe"
        def verify(version,label):
            assert (base/"active-version.txt").read_text().strip()==version
            assert bridge.is_file()
            with subprocess.Popen([str(bridge),"synthetic path with spaces.sqlite3"],env={**os.environ,"MEMORY_TOKEN":"synthetic-token"},stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    try:
                        # The client must receive the response before it closes its input.
                        proc.stdin.write(b"synthetic request\n");proc.stdin.flush()
                        future=pool.submit(lambda:[proc.stdout.readline().decode().rstrip("\r\n") for _ in range(4)])
                        assert future.result(timeout=8)==[label,"synthetic path with spaces.sqlite3","synthetic-token","synthetic request"]
                        proc.stdin.close()
                        assert proc.wait(timeout=5)==0
                        assert proc.stderr.read().decode().strip()=="fixture stderr"
                    finally:
                        if proc.poll() is None:proc.kill();proc.wait(timeout=5)
            assert (app/"memory.sqlite3").read_bytes()==b"synthetic owner data"
        assert install("0.7.0-preview.9","first")==0
        verify("0.7.0-preview.9","first")
        assert install("0.7.0-preview.10","second")==0
        verify("0.7.0-preview.10","second")
        assert (base/"0.7.0-preview.9"/"MemoryMCP.exe").exists()
        assert install("0.7.0-preview.8","old")!=0
        verify("0.7.0-preview.10","second")
        print("PASS stable MCP path follows upgrades, argument and stdio forwarding, owner data unchanged, downgrade refused")
if __name__=="__main__":main()
