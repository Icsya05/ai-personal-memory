"""Windowed launcher for the portable Windows build."""
import ctypes

from personal_memory.workspace import main


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        ctypes.windll.user32.MessageBoxW(None, str(error), "拾忆 · 无法打开记忆库", 16)
        raise SystemExit(1)