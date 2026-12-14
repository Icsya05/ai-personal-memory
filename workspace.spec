# Run PyInstaller from the repository root on Windows.
from PyInstaller.utils.hooks import copy_metadata


def build(script, name, console):
    analysis = Analysis([script], datas=[("personal_memory/web", "personal_memory/web"),
                                         *copy_metadata("mcp")],
                        excludes=["playwright", "tkinter", "pytest", "numpy", "onnxruntime"])
    exe = EXE(PYZ(analysis.pure), analysis.scripts, [], exclude_binaries=True,
              name=name, console=console, upx=False, icon="memory.ico")
    return exe, analysis.binaries, analysis.datas


desktop = build("memory_desktop.py", "拾忆", False)
bridge = build("memory_mcp.py", "MemoryMCP", True)
COLLECT(*desktop, *bridge, name="PersonalMemory", upx=False)