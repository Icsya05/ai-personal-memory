# Run PyInstaller from the repository root on Windows.
import os
from PyInstaller.utils.hooks import copy_metadata, collect_dynamic_libs
import ssl, runpy
from pathlib import Path
ssl_policy_data = runpy.run_path(str(Path(SPECPATH) / "tools" / "frozen_ssl_policy.py"))["ssl_policy_data"]
ssl_datas = ssl_policy_data(ssl)

semantic = os.environ.get("MEMORY_BUILD_EMBEDDINGS") == "1"


def build(script, name, console):
    native = ["webview.platforms.winforms", "webview.platforms.edgechromium", "pystray._win32"] if script == "memory_desktop.py" else []
    analysis = Analysis([script], hiddenimports=native, datas=[("personal_memory/web", "personal_memory/web"), ("memory.ico","personal_memory/web"),
                                         ("docs/guide/shiyi-memory-rules.txt", "docs/guide"),
                                         *copy_metadata("mcp"), *ssl_datas],
                        binaries=collect_dynamic_libs("onnxruntime") if semantic else [],
                        excludes=["playwright", "tkinter", "pytest", "huggingface_hub", "sqlite_vec"]
                        + ([] if semantic else ["numpy", "onnxruntime", "tokenizers"]))
    exe = EXE(PYZ(analysis.pure), analysis.scripts, [], exclude_binaries=True,
              name=name, console=console, upx=False, icon="memory.ico")
    return exe, analysis.binaries, analysis.datas


desktop = build("memory_desktop.py", "ʰ��", False)
bridge = build("memory_mcp.py", "MemoryMCP", True)
COLLECT(*desktop, *bridge, name="PersonalMemory", upx=False)
