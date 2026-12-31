"""Owner-bound, device-local task folders. Only registered filenames are readable."""
from contextlib import ExitStack, contextmanager
from datetime import date
import hashlib
import io
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit
from uuid import uuid4
from xml.etree import ElementTree
import zipfile

from . import material_files
from .store import Problem, string

MARKER = "【拾忆资料文件 v1】"
SUFFIXES = {".pdf", ".txt", ".md", ".docx"}
READ_LIMIT = 32 * 1024 * 1024
DOWNLOAD_LIMIT = 256 * 1024 * 1024
PRIVATE_COMPONENTS = {"appdata", "windows", "programdata", "program files",
                      "program files (x86)", "system volume information", "$recycle.bin"}
FILE_ERROR = "本机资料不可用，请核对目录、文件格式、大小与校验值。"


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS local_material_folders(
        task_id TEXT PRIMARY KEY, path TEXT NOT NULL, identity TEXT NOT NULL, generation TEXT NOT NULL)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS purge_local_material_folder AFTER DELETE ON projects
        BEGIN DELETE FROM local_material_folders WHERE task_id=OLD.id; END""")


def validate_manifest(row):
    name = row["title"]
    if (len(name) > 120 or name.startswith(".") or name[-1:] in (" ", ".")
            or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', name)
            or Path(name).suffix.lower() not in SUFFIXES
            or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])", name.split(".")[0].strip(), re.I)):
        raise Problem(400, "请填目录内的单个 PDF、TXT、MD 或 DOCX 文件名。")
    try:
        material_files.file_version_and_hash(row["edition"])
        if row["source"]:
            url = material_files.validate_url(row["source"])
            if urlsplit(url).query or urlsplit(url).fragment:
                raise ValueError("Use a stable URL")
    except ValueError:
        raise Problem(400, "请使用无查询参数的直接 HTTPS 地址，SHA-256 应为 64 位十六进制。") from None


def _folder_path(raw):
    path = Path(raw)
    if (not path.is_absolute() or len(path.parts) < 2 or len(path.parts) > 48
            or any(p.startswith(".") or p.rstrip(" .") != p
                   or p.casefold() in PRIVATE_COMPONENTS for p in path.parts[1:])):
        raise ValueError("Use a dedicated absolute folder")
    if os.name == "nt" and not re.fullmatch(r"[A-Za-z]:\\", path.anchor):
        raise ValueError("Use a drive-local folder")
    if os.name != "nt" and path.parts[1] in {"dev", "etc", "proc", "sys", "usr", "boot", "root"}:
        raise ValueError("Use a personal folder")
    return path


def _windows_open(path, *, directory, root=False):
    import pywintypes
    import win32con
    import win32file
    flags = win32file.FILE_FLAG_OPEN_REPARSE_POINT
    access = win32con.GENERIC_READ
    if directory:
        flags |= win32con.FILE_FLAG_BACKUP_SEMANTICS
        access = 0x80  # FILE_READ_ATTRIBUTES (not exported by pywin32)
    try:
        handle = win32file.CreateFile(str(path), access,
            win32con.FILE_SHARE_READ | (win32con.FILE_SHARE_WRITE if directory else 0),
            None, win32con.OPEN_EXISTING, flags, None)
    except pywintypes.error as error:
        raise OSError("Unable to open the local item") from error
    try:
        attrs, _, _, _, volume, _, _, links, high, low = win32file.GetFileInformationByHandle(handle)
        if (attrs & (0x400 if root else 0x406) or bool(attrs & 0x10) != directory
                or (not directory and (links != 1 or win32file.GetFileType(handle) != 1))):
            raise ValueError("Unsupported file attributes")
        return handle, f"{volume}:{(high << 32) | low}"
    except BaseException:
        handle.Close()
        raise


class Folder:
    def __init__(self, path, fd, identity):
        self.path, self.fd, self.identity = path, fd, identity

    def stat(self, name):
        if self.fd is None:
            return (self.path / name).lstat()
        return os.stat(name, dir_fd=self.fd, follow_symlinks=False)

    @contextmanager
    def open(self, name, maximum):
        attrs = self.stat(name)
        if not _regular(attrs) or attrs.st_size > maximum:
            raise ValueError("Not a regular file within the limit")
        if self.fd is None:
            import msvcrt
            handle, _ = _windows_open(self.path / name, directory=False)
            try:
                fd = msvcrt.open_osfhandle(int(handle), os.O_RDONLY | os.O_BINARY)
            except OSError:
                handle.Close()
                raise
            handle.Detach()
        else:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        with os.fdopen(fd, "rb") as file:
            before = os.fstat(file.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_size > maximum
                    or (self.fd is not None and (not _regular(before) or not os.path.samestat(attrs, before)))):
                raise ValueError("File changed")
            yield file, before.st_size
            after = os.fstat(file.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                    after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise ValueError("File changed while reading")

    def install(self, name, src, digest):
        temp = f".shiyi-part-{uuid4().hex}"
        target = self.path / name if self.fd is None else name
        stage = self.path / temp if self.fd is None else temp
        fd = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                     0o600, dir_fd=self.fd)
        try:
            with os.fdopen(fd, "wb") as out, src.open("rb") as file:
                copy_hash = hashlib.sha256()
                total = 0
                while block := file.read(128 * 1024):
                    total += len(block)
                    if total > DOWNLOAD_LIMIT:
                        raise ValueError("Local copy is too large")
                    copy_hash.update(block)
                    out.write(block)
                if copy_hash.hexdigest() != digest:
                    raise ValueError("Download changed")
                out.flush()
                os.fsync(out.fileno())
            if self.fd is None:
                os.rename(stage, target)  # Windows rename preserves existing destinations.
            else:
                os.link(stage, target, src_dir_fd=self.fd, dst_dir_fd=self.fd, follow_symlinks=False)
        finally:
            try:
                os.unlink(stage, dir_fd=self.fd)
            except FileNotFoundError:
                pass


def _regular(info):
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not (getattr(info, "st_file_attributes", 0) & (0x400 | 0x4 | 0x2)))


@contextmanager
def open_folder(raw, identity=None):
    path = _folder_path(raw)
    with ExitStack() as stack:
        if os.name == "nt":
            from ctypes import WinDLL, c_wchar_p
            if WinDLL("kernel32").GetDriveTypeW(c_wchar_p(path.anchor)) not in (2, 3):
                raise ValueError("Only removable and fixed local drives are supported")
            # Pin every ancestor without delete sharing so a rename cannot swap in a junction.
            for directory in (*reversed(path.parents), path):
                handle, actual = _windows_open(directory, directory=True, root=directory == path.parents[-1])
                stack.callback(handle.Close)
            if os.path.normcase(os.path.realpath(path, strict=True)) != os.path.normcase(str(path)):
                raise ValueError("Use the folder's canonical local path")
            fd = None
        else:
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            fd = os.open(path.anchor, flags)
            try:
                for component in path.parts[1:]:
                    child = os.open(component, flags, dir_fd=fd)
                    os.close(fd)
                    fd = child
            except BaseException:
                os.close(fd)
                raise
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            actual = f"{info.st_dev}:{info.st_ino}"
        if identity is not None and identity != actual:
            raise ValueError("Folder changed since binding")
        yield Folder(path, fd, actual)


def binding(db, task_id):
    row = db.execute("SELECT path,identity,generation FROM local_material_folders WHERE task_id=?",
                     (task_id,)).fetchone()
    return tuple(row) if row else None


def _change_folder(lib, task_id, data):
    from . import projects

    path = data.get("path")
    if set(data) != {"task_id", "path"} or not isinstance(path, str) or len(path) > 1024:
        raise Problem(400, "请选择本机任务目录。")
    if path:
        try:
            with open_folder(path) as folder:
                target = folder.path
                home = lib.vault.home.absolute()
                if home == target or home in target.parents or target in home.parents:
                    raise ValueError("The vault is outside task material scope")
                bound = (str(target), folder.identity, uuid4().hex)
        except (ValueError, OSError):
            raise Problem(400, "请选择独立的本机资料目录，目录不能包含链接或拾忆数据目录。") from None
    else:
        bound = None
    with lib.connection(write=True) as db:
        projects.task(db, task_id)
        if bound:
            db.execute("INSERT OR REPLACE INTO local_material_folders VALUES (?,?,?,?)", (task_id, *bound))
        else:
            db.execute("DELETE FROM local_material_folders WHERE task_id=?", (task_id,))
    return {"bound": bool(bound)}


LIVE_MANIFEST = ("kind='material' AND body=? AND occurred_on<=? "
                 "AND (valid_until='' OR valid_until>=?) AND user_id='local'")


def _identity(db, client, task_id, run, entry, version):
    from . import projects

    if run is not None:
        task_id = projects.resolve(db, client, run)["id"]
    else:
        projects.task(db, task_id)
    today = date.today().isoformat()
    row = db.execute(f"""SELECT id,version,title,source,edition,occurred_on,valid_until
        FROM project_entries WHERE task_id=? AND id=? AND {LIVE_MANIFEST}""",
        (task_id, entry, MARKER, today, today)).fetchone()
    if not row or row["version"] != version:
        raise Problem(409, "资料已变更、过期或不属于此任务，请刷新。")
    bound = binding(db, task_id)
    if not bound:
        raise Problem(409, "请先在本机绑定此任务的资料目录。")
    row = dict(row)
    validate_manifest(row)
    return row, bound


def _manifest_page(db, task_id, query, offset):
    today = date.today().isoformat()
    return [dict(row) for row in db.execute(f"""SELECT id,version,title,source,edition,occurred_on,valid_until
        FROM project_entries WHERE task_id=? AND {LIVE_MANIFEST}
        AND instr(lower(title), lower(?))>0 ORDER BY title,id LIMIT 13 OFFSET ?""",
        (task_id, MARKER, today, today, query.strip(), offset))]


def listing(lib, client, *, task_id=None, run=None, query="", offset=0):
    from . import projects

    if type(offset) is not int or not 0 <= offset <= 100_000 or not isinstance(query, str) or len(query) > 120:
        raise Problem(400, "请缩短文件名查询或检查页码。")
    with lib.connection() as db:
        db.execute("BEGIN")
        task_id = projects.resolve(db, client, run)["id"] if run is not None else projects.task(db, task_id)["id"]
        rows = _manifest_page(db, task_id, query, offset)
        bound = binding(db, task_id)
    files = [dict(row, local_present=False) for row in rows[:12]]
    available = False
    if bound:
        try:
            with open_folder(*bound[:2]) as folder:
                available = True
                for row in files:
                    try:
                        validate_manifest(row)
                        row["local_present"] = _regular(folder.stat(row["title"]))
                    except (Problem, OSError, ValueError):
                        pass
        except (OSError, ValueError):
            pass
    result = {"files": files, "bound": bool(bound), "folder_available": available,
              "next_offset": offset + 12 if len(rows) > 12 else None}
    # File probes can outlive the initial DB read. Recheck the task authority,
    # exact ordered manifest page (including the lookahead) and folder generation.
    with lib.connection() as db:
        db.execute("BEGIN")
        if run is not None:
            if projects.resolve(db, client, run)["id"] != task_id:
                raise Problem(409, "任务已变更，请重新查看资料。")
        else:
            projects.task(db, task_id)
        if binding(db, task_id) != bound or _manifest_page(db, task_id, query, offset) != rows:
            raise Problem(409, "资料或本机目录已变更，请重新查看资料。")
    if run is None and bound:
        result["path"] = bound[0]
    return result


def _docx(file):
    with zipfile.ZipFile(file) as archive:
        members = archive.infolist()
        if len(members) > 1000:
            raise ValueError("The DOCX has too many members")
        parts = [item for item in members if item.filename == "word/document.xml"]
        if len(parts) != 1 or parts[0].file_size > 8 * 1024 * 1024 or parts[0].flag_bits & 1:
            raise ValueError("Unsupported DOCX body")
        with archive.open(parts[0]) as doc:
            xml = doc.read(8 * 1024 * 1024 + 1).decode("utf-8-sig")
        if len(xml) > 8 * 1024 * 1024 or "<!DOCTYPE" in xml or "<!ENTITY" in xml:
            raise ValueError("Unsupported DOCX XML")
        root = ElementTree.fromstring(xml)
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        return "\n".join("".join(part.text or "" for part in p.iter(ns + "t"))
                         for p in root.iter(ns + "p"))


def _extract(file, filename, page):
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader
        doc = PdfReader(file)
        if doc.is_encrypted or not 1 <= page <= len(doc.pages) <= 1000:
            raise ValueError("Unsupported PDF page")
        return doc.pages[page - 1].extract_text() or "", len(doc.pages)
    if page != 1:
        raise ValueError("Text uses page one")
    if suffix == ".docx":
        return _docx(file), 1
    return file.read(READ_LIMIT + 1).decode("utf-8-sig"), 1


def _download_digest(file):
    sha = hashlib.sha256()
    total = 0
    while block := file.read(128 * 1024):
        total += len(block)
        if total > DOWNLOAD_LIMIT:
            raise ValueError("File grew beyond the download limit")
        sha.update(block)
    return sha.hexdigest()


def read(lib, client, run, entry, version, part):
    from . import projects

    if type(version) is not int:
        raise Problem(400, "请使用资料列表返回的版本编号。")
    page, start = projects.page_offset(part)
    with lib.connection() as db:
        db.execute("BEGIN")
        row, bound = _identity(db, client, None, run, entry, version)
    try:
        with open_folder(*bound[:2]) as folder, folder.open(row["title"], READ_LIMIT) as (file, _):
            raw = file.read(READ_LIMIT + 1)
            if len(raw) > READ_LIMIT:
                raise ValueError("File grew beyond the read limit")
        actual = hashlib.sha256(raw).hexdigest()
        expected = material_files.file_version_and_hash(row["edition"])[1]
        if expected and expected != actual:
            raise ValueError("Wrong file")
        text, pages = _extract(io.BytesIO(raw), row["title"], page)
        if len(text) > 1_500_000:
            raise ValueError("Divide oversized text into chapters")
        text = text.replace("\x00", "").replace("\f", "\n")
    except Exception:
        # Parser and path errors can contain absolute paths and excerpts.
        raise Problem(400, FILE_ERROR) from None
    if start >= max(1, len(text)):
        raise Problem(404, "该段落不存在。")
    with lib.connection() as db:
        db.execute("BEGIN")
        if (row, bound) != _identity(db, client, None, run, entry, version):
            raise Problem(409, "资料或本机目录已变更，请刷新。")
    following = (f"{page}.{start // 700 + 5}" if start + 2800 < len(text)
                 else f"{page + 1}.1" if page < pages else None)
    return dict(row, kind="material", part=part, excerpt=text[start:start + 2800], next_part=following,
                pages=pages, sha256=actual)


def download(lib, task_id, entry, version):
    with lib.connection() as db:
        db.execute("BEGIN")
        row, bound = _identity(db, None, task_id, None, entry, version)
    cache = lib.vault.home / "material-files"
    expected_version, expected = material_files.file_version_and_hash(row["edition"])
    try:
        with open_folder(*bound[:2]) as folder:
            try:
                with folder.open(row["title"], DOWNLOAD_LIMIT) as (file, size):
                    if expected and _download_digest(file) != expected:
                        raise ValueError("Keep the existing file")
                    with lib.connection() as db:
                        db.execute("BEGIN")
                        if (row, bound) != _identity(db, None, task_id, None, entry, version):
                            raise Problem(409, "资料或本机目录已变更，请刷新。")
                    return {"status": "existing", "bytes": size, "verified": bool(expected)}
            except FileNotFoundError:
                pass
        if not row["source"] or cache.is_symlink():
            raise ValueError("Missing source or unsafe cache")
        cache.mkdir(parents=True, exist_ok=True)
        obj = material_files.download_to_cache(row["source"], cache,
            version=expected_version, expected_sha256=expected, max_bytes=DOWNLOAD_LIMIT)
        if expected and obj.name != expected:
            raise ValueError("Wrong downloaded object")
        with lib.connection(write=True) as db:
            if (row, bound) != _identity(db, None, task_id, None, entry, version):
                raise Problem(409, "资料或本机目录已变更，请刷新。")
            with open_folder(*bound[:2]) as folder:
                folder.install(row["title"], obj, obj.name)
        return {"status": "downloaded", "verified": bool(expected)}
    except (OSError, ValueError, material_files.http.client.HTTPException):
        raise Problem(400, "无法补齐资料。请核对下载地址、目录、空间和校验值。已有文件保留。") from None


def dispatch(lib, path, data):
    task_id = string(data, "task_id", 32)
    if path == "/projects/local-materials/bind":
        return _change_folder(lib, task_id, data)
    if path == "/projects/local-materials/list" and set(data) <= {"task_id", "query", "offset"}:
        return listing(lib, None, task_id=task_id, query=data.get("query", ""), offset=data.get("offset", 0))
    if path == "/projects/local-materials/download" and set(data) == {"task_id", "id", "version"}:
        if type(data["version"]) is int:
            return download(lib, task_id, string(data, "id", 64), data["version"])
    raise Problem(400, "请选择已保存的任务资料。")
