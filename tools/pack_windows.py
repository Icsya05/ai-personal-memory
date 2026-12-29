"""Bundle a PyInstaller output folder plus the local quick start and notices."""
import os
import sys
from importlib.metadata import distributions
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

if __package__:
    from .build_project_defaults import cloud_script
else:
    from build_project_defaults import cloud_script

root = Path(__file__).resolve().parents[1]


def pack(folder, target):
    for name in ("拾忆.exe", "MemoryMCP.exe", "_internal/personal_memory/web/index.html"):
        if not (folder / name).is_file():
            raise FileNotFoundError(name)
    files = sorted(file for file in folder.rglob("*") if file.is_file())
    for file in files:
        if (file.name.lower() in (".env", "clients.json") or
                file.suffix.lower() in (".sqlite", ".db", ".sqlite3", ".log") or
                (file.relative_to(folder).parts[0] not in ("_internal", "拾忆.exe", "MemoryMCP.exe"))):
            raise ValueError(f"unexpected file in build directory: {file}")
    asset = folder / "_internal/personal_memory/web/cloud.js"
    project_file = os.environ.get("SHIYI_DEFAULT_PROJECT_FILE")
    injected = cloud_script(asset.read_bytes(), project_file) if project_file else None
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for file in files:
            member = Path("PersonalMemory") / file.relative_to(folder)
            if file == asset and injected is not None:
                archive.writestr(member.as_posix(), injected)
            else:
                archive.write(file, member)
        archive.writestr("PersonalMemory/开始试用.txt", (root / "开始试用.txt").read_text(encoding="utf-8").encode("utf-8-sig"))
        notices = "PersonalMemory/_internal/licenses/"
        archive.write(Path(sys.base_prefix) / "LICENSE.txt", notices + "Python.txt")
        for package in distributions():
            name = package.metadata["Name"]
            for file in package.files or []:
                if not file.parts[0].endswith(".dist-info"):
                    continue
                if file.name.lower().startswith(("license", "notice", "copying")) and file.locate().is_file():
                    path = notices + name + "/" + "/".join(file.parts[1:])
                    if path not in archive.NameToInfo:
                        archive.write(file.locate(), path)


if __name__ == "__main__":
    pack(Path(sys.argv[1]), Path(sys.argv[2]))
