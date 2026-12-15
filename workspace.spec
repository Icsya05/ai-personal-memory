# Run PyInstaller from the repository root on Windows.
import os
from PyInstaller.utils.hooks import copy_metadata, collect_dynamic_libs

semantic = os.environ.get("MEMORY_BUILD_EMBEDDINGS") == "1"


def build(script, name, console):
    analysis = Analysis([script], datas=[("personal_memory/web", "personal_memory/web"),
                                         *copy_metadata("mcp")],
                        binaries=collect_dynamic_libs("onnxruntime") if semantic else [],
                        excludes=["playwright", "tkinter", "pytest", "huggingface_hub", "sqlite_vec"]
                        + ([] if semantic else ["numpy", "onnxruntime", "tokenizers"]))
    exe = EXE(PYZ(analysis.pure), analysis.scripts, [], exclude_binaries=True,
              name=name, console=console, upx=False, icon="memory.ico")
    return exe, analysis.binaries, analysis.datas


desktop = build("memory_desktop.py", "拾忆", False)
bridge = build("memory_mcp.py", "MemoryMCP", True)
COLLECT(*desktop, *bridge, name="PersonalMemory", upx=False)
