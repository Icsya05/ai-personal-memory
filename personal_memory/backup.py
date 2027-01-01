"""Owner-only backups. Only data crosses devices, never SQL, tokens or search indexes."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import index, projects, reference_archive, reference_catalog
from .store import Problem, Store, string

MAGIC = b"SHIYI-W1"
LIMIT = 32 * 1024 * 1024
KEEP = 12
NAME = re.compile(r"win-\d{8}-\d{12}-[0-9a-f]{8}\.shiyi")
TABLES = {
    **projects.TABLES,
    "memory_topics": "id,name",
    "memory_topic_names": "name,topic_id",
    "memories": "id,app,source_id,fingerprint,text,method,topic,subject,kind,fact_key,occurred_on,"
                "valid_until,updated_at,version,deleted,superseded_by,topic_id",
    "notion_documents": "memory_id,section,properties,body",
}


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def derive(password, salt):
    if not isinstance(password, str) or not 10 <= len(password.strip()) <= 256:
        raise Problem(400, "请使用 10 至 256 个字符的备份密码。")
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000, dklen=32)


def seal(clear, salt, key):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    header = MAGIC + salt + os.urandom(12)
    return header + AESGCM(key).encrypt(header[-12:], clear, header)


def unlock(blob, password):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not blob.startswith(MAGIC) or not 52 < len(blob) <= LIMIT + 52:
        raise Problem(400, "请选择 Windows 版导出的加密备份文件。")
    try:
        return AESGCM(derive(password, blob[8:24])).decrypt(blob[24:36], blob[36:], blob[:36])
    except InvalidTag:
        raise Problem(400, "密码不正确或文件已损坏，原记忆未改动。") from None


def protect(data, decrypt=False):
    # Local restore points and the auto-export key stay bound to the Windows account.
    import win32crypt
    try:
        if decrypt:
            return win32crypt.CryptUnprotectData(data, None, None, None, 1)[1]
        return win32crypt.CryptProtectData(data, "Shiyi", None, None, None, 1)
    except Exception:
        raise Problem(400, "无法使用当前 Windows 账户打开或保存本机备份。") from None


def write_file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def versions(folder):
    return sorted((p for p in folder.glob("win-*.shiyi")
                   if NAME.fullmatch(p.name) and p.is_file() and not p.is_symlink()), reverse=True)


def save_version(folder, content):
    name = datetime.now(timezone.utc).strftime("win-%Y%m%d-%H%M%S%f-") + secrets.token_hex(4) + ".shiyi"
    write_file(folder / name, content)
    for path in versions(folder)[KEEP:]:
        path.unlink(missing_ok=True)


def _snapshot(db, include_references=True):
    data = {"format": 1}
    for table, columns in TABLES.items():
        where = ("memory_id IN (SELECT id FROM memories WHERE user_id='local' AND deleted=0)"
                 if table == "notion_documents" else "user_id='local'")
        data[table] = [dict(row) for row in db.execute(
            f"SELECT {columns} FROM {table} WHERE {where} ORDER BY rowid")]
    if include_references:
        state, known = reference_archive._state(db)
        pending=json.loads(db.execute("SELECT pending FROM association_cloud_state").fetchone()[0])
        removed=[r[0] for r in db.execute("SELECT id FROM task_unlinks ORDER BY id")]
        if pending:
            blocked={r["id"] for r in data["memories"] if r["deleted"] or r["subject"]!="self"}
            removed.extend(r["id"][1:] for r in pending if r["ref_id"] in blocked)
            pending=[r for r in pending if r["ref_id"] not in blocked]
        if pending or removed:
            # Only portable data, never transport revisions, credentials or grants.
            data["associations"]=dict(pending=pending,removed=removed)
        if state["rows"] or known or "associations" in data:
            data["format"] = 7 if "associations" in data else 6
            data["reference_archive"] = dict(rows=state["rows"], legacy=known)
            # Original IDs already carry their own provenance on restore.
            copies={k:v for k,v in state["restored"].items() if k!=v}
            if copies:
                data["reference_archive"]["restored"]=copies
            clear = dump(data)
            if len(clear)>LIMIT: raise Problem(413, "Backup exceeds 32 MB")
            return clear
    if data["projects"]:
        if any(row[k] for row in data["project_entries"] for k in projects.EXTRA_FIELDS):
            data["format"]=5
        else:
            for row in data["project_entries"]:
                for k in projects.EXTRA_FIELDS:
                    del row[k]
        if any(row["next_step"] for row in data["project_entries"]) or any(row["target_on"] for row in data["projects"]):
            data["format"]=max(data["format"],4)
        if data["format"]<4:
            for row in data["projects"]:
                del row["target_on"]
            for row in data["project_entries"]:
                del row["next_step"]
        if data["format"]<4 and any(row["label_rules"] for row in data["projects"]):
            data["format"]=3
        elif data["format"]<4:
            data["format"]=2
            for row in data["projects"]:
                del row["label_rules"]
    else:
        for name in projects.TABLES:
            del data[name]
    clear = dump(data)
    if len(clear) > LIMIT:
        raise Problem(413, "备份内容超过 32 MB，未生成新备份。")
    return clear


def snapshot(db, include_references=True):
    clear = _snapshot(db, include_references)
    policies = [r[0] for r in db.execute("""SELECT t.memory_id FROM memory_task_only t
        JOIN memories m ON m.id=t.memory_id WHERE m.user_id='local' AND m.deleted=0
        AND m.subject='self' ORDER BY t.memory_id""")]
    registers=[dict(r) for r in db.execute("SELECT id,retention,change_id FROM memory_retention_register ORDER BY id")]
    if policies or registers:
        clear = dump({"format": 8, "base": json.loads(clear), "task_only": policies,"registers":registers})
        if len(clear) > LIMIT: raise Problem(413, "备份内容超过 32 MB，未生成新备份。")
    return clear


def validate(lib, clear):
    data = json.loads(clear)
    if isinstance(data,dict) and data.get("format")==8:
        if set(data) not in ({"format","base","task_only"},{"format","base","task_only","registers"}) or not isinstance(data["base"],dict) or data["base"].get("format") not in range(1,8):
            raise ValueError()
        policies=data["task_only"]
        if (not isinstance(policies,list) or len(policies)>100000 or
                any(not isinstance(k,str) or not re.fullmatch("[0-9a-f]{32}",k) for k in policies)
                or len(set(policies))!=len(policies)): raise ValueError()
        base,count=validate(lib,dump(data["base"]))
        live={m["id"] for m in base["memories"] if not m["deleted"] and m["subject"]=="self"}
        if not set(policies)<=live: raise ValueError()
        from . import retention_exchange as rx
        registers=data.get("registers",[])
        if not isinstance(registers,list) or len(registers)>100000: raise ValueError()
        for row in registers: rx.validate(row)
        if len({r["id"] for r in registers})!=len(registers): raise ValueError()
        base["task_only"]=policies
        base["retention_registers"]=registers
        return base,count
    if not isinstance(data, dict) or data.get("format") not in (1,2,3,4,5,6,7):
        raise ValueError()
    if data["format"]==1:
        for name in projects.TABLES:
            data[name]=[]
    if data["format"]<5:
        if not isinstance(data["project_entries"],list):
            raise ValueError()
        for row in data["project_entries"]:
            if not isinstance(row,dict) or any(k in row for k in projects.EXTRA_FIELDS):
                raise ValueError()
            row.update(dict.fromkeys(projects.EXTRA_FIELDS,""))
    if data["format"] in (2,3):
        if not isinstance(data["projects"],list):
            raise ValueError()
        for row in data["projects"]:
            if not isinstance(row,dict) or "target_on" in row:
                raise ValueError()
            row["target_on"]=""
        if not isinstance(data["project_entries"],list):
            raise ValueError()
        for row in data["project_entries"]:
            if not isinstance(row,dict) or "next_step" in row:
                raise ValueError()
            row["next_step"]=""
    if data["format"]==2:
        if not isinstance(data["projects"],list):
            raise ValueError()
        for row in data["projects"]:
            if not isinstance(row,dict) or "label_rules" in row:
                raise ValueError()
            row["label_rules"]=""
    for table, columns in TABLES.items():
        fields = set(columns.split(","))
        if not isinstance(data[table], list):
            raise ValueError()
        for row in data[table]:
            if not isinstance(row, dict) or row.keys() != fields:
                raise ValueError()
            if any(v is not None and not isinstance(v, str) for k,v in row.items() if k not in ("deleted","version")):
                raise ValueError()
    topics = {string(r,"id",64):string(r,"name",150) for r in data["memory_topics"]}
    aliases = {string(r,"name",150).casefold():r["topic_id"] for r in data["memory_topic_names"]}
    if (len(topics) != len(data["memory_topics"]) or len(aliases) != len(data["memory_topic_names"])
            or not set(aliases.values()) <= topics.keys()
            or any(aliases.get(name.casefold()) != k for k,name in topics.items())):
        raise ValueError()
    ids, live, sources = set(), set(), set()
    for row in data["memories"]:
        ident = string(row,"id",64)
        source = (string(row,"app",200), string(row,"source_id",200))
        if (ident in ids or source in sources or type(row["version"]) is not int
                or not 1 <= row["version"] < 2**62 or type(row["deleted"]) is not int
                or row["deleted"] not in (0,1)):
            raise ValueError()
        string(row,"updated_at",64)
        ids.add(ident)
        sources.add(source)
        if row["deleted"]:
            if any(row[k] is not None for k in ("text","method","topic","subject","fact_key","kind","topic_id")):
                raise ValueError()
        else:
            if row["topic_id"] not in topics or topics[row["topic_id"]] != row["topic"]:
                raise ValueError()
            lib.clean(row,"local")
            live.add(ident)
    if any(r["superseded_by"] is not None and r["superseded_by"] not in ids for r in data["memories"]):
        raise ValueError()
    attached = set()
    for row in data["notion_documents"]:
        if (row["memory_id"] not in live or row["memory_id"] in attached
                or row["section"] not in ("practice","profile","plans","notes")
                or not isinstance(row["body"],str) or not isinstance(json.loads(row["properties"]),dict)):
            raise ValueError()
        attached.add(row["memory_id"])
    projects.validate(data)
    if data["format"]==7:
        extra=data.get("associations")
        if not isinstance(extra,dict) or set(extra)!={"pending","removed"}:
            raise ValueError()
        pending,removed=extra["pending"],extra["removed"]
        if not isinstance(pending,list) or not isinstance(removed,list):
            raise ValueError()
        ids={r["id"] for r in data["project_entries"]}
        tasks={r["id"] for r in data["projects"]}
        blocked={m["id"] for m in data["memories"] if m["deleted"] or m["subject"]!="self"}
        pairs=set()
        for key in removed:
            if not isinstance(key,str) or not re.fullmatch("[0-9a-f]{32}",key) or key in ids:
                raise ValueError()
            ids.add(key)
        for row in pending:
            if (not isinstance(row,dict) or set(row)!={"id","task_id","kind","ref_id","occurred_on","updated_at"}
                    or row["kind"]!="link" or any(not isinstance(v,str) for v in row.values())
                    or not re.fullmatch("L[0-9a-f]{32}",row["id"]) or row["id"][1:] in ids
                    or not re.fullmatch("T[0-9A-F]{12}",row["task_id"]) or row["task_id"] in tasks
                    or not re.fullmatch("[0-9a-f]{32}",row["ref_id"]) or row["ref_id"] in blocked
                    or (row["task_id"],row["ref_id"]) in pairs):
                raise ValueError()
            ids.add(row["id"][1:])
            pairs.add((row["task_id"],row["ref_id"]))
            projects.content(row)
            string(row,"updated_at",64)
    elif "associations" in data:
        raise ValueError()
    if data["format"]>=6:
        archive=data["reference_archive"]
        if (not isinstance(archive,dict) or set(archive)-{"rows","legacy","restored"}
                or not isinstance(archive.get("rows"),list) or not isinstance(archive.get("legacy"),dict)):
            raise ValueError()
        archive["rows"]=[reference_archive.validate(r) for r in archive["rows"]]
        row_ids={r["id"] for r in archive["rows"]}
        if len(row_ids)!=len(archive["rows"]):
            raise ValueError()
        restored=archive.get("restored",{})
        if (not isinstance(restored,dict) or not restored.keys()<=row_ids
                or any(not isinstance(source,str) or not reference_archive.ID.fullmatch(source)
                       for source in restored.values())):
            raise ValueError()
        if len(reference_archive.dump(archive["rows"]).encode())>12*1024*1024:
            raise ValueError()
        if any(not reference_archive.ID.fullmatch(k) or not isinstance(v,str) or
               (v not in ("removed","excluded") and not reference_archive.HASH.fullmatch(v))
               for k,v in archive["legacy"].items()):
            raise ValueError()
    elif "reference_archive" in data:
        raise ValueError()
    return data, len(live)


def apply_snapshot(lib, db, data):
    # Fixed schema and parameterized inserts. The caller owns the rollback boundary.
    if db.execute("SELECT 1 FROM memories WHERE user_id!='local' LIMIT 1").fetchone():
        raise Problem(409, "请使用独立的拾忆桌面数据库。")
    prior,_=reference_archive._state(db)
    db.execute("DELETE FROM restore_pending")
    # A missing task in an older backup is not a request to delete it on other devices.
    db.execute("UPDATE task_cloud_state SET base='null' WHERE id=1")
    db.execute("UPDATE association_cloud_state SET restoring=1,base='null',pending='[]'")
    db.execute("UPDATE vault_revision SET n=n+1 WHERE id=1")
    for table in ("project_access","project_runs","project_search","project_entries","projects",
                  "memory_terms","memory_readers","memory_vectors","memory_method_vectors",
                  "notion_documents","memories","memory_topic_names","memory_topics"):
        db.execute(f"DELETE FROM {table}")
    extra=data.get("associations",{})
    db.executemany("INSERT OR IGNORE INTO task_unlinks VALUES (?)",[(k,) for k in extra.get("removed",[])])
    db.execute("UPDATE association_cloud_state SET restoring=0")
    retired={r[0] for r in db.execute("SELECT id FROM retired_tasks")}
    removed={r[0] for r in db.execute("SELECT id FROM task_unlinks")}
    pending=[r for r in extra.get("pending",[]) if r["id"][1:] not in removed and r["task_id"] not in retired]
    db.execute("UPDATE association_cloud_state SET pending=?",(json.dumps(pending),))
    # Verify the permitted subset even when an old snapshot predates a local unlink.
    prior_entries=data["project_entries"]
    data["project_entries"]=[r for r in prior_entries if r["kind"]!="link" or
                             (r["id"] not in removed and r["task_id"] not in retired)]
    filtered=len(data["project_entries"])!=len(prior_entries)
    for table, columns in TABLES.items():
        for original in data[table]:
            row = dict(original)
            if table != "notion_documents":
                row["user_id"] = "local"
            if table == "memory_topic_names":
                row["name_key"] = row["name"].casefold()
            if table == "memories":
                row["readers"] = "[]"
                if not row["deleted"]:
                    row.update(lib.clean(original,"local"))
            # Keys are the exact allowlist enforced in validate(), plus fixed derived columns.
            db.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join(':'+k for k in row)})", row)
            if table=="project_entries":
                projects.project(db,row)
            if table == "memories" and not row["deleted"]:
                index.project(db, row["id"], "local", row)
    db.execute("""INSERT INTO restore_pending SELECT id FROM memories
                  WHERE user_id='local' AND (subject='self' OR deleted=1)""")
    db.execute("DELETE FROM memory_task_only")
    db.execute("DELETE FROM memory_retention_register")
    db.executemany("INSERT INTO memory_retention_register VALUES (:id,:retention,:change_id)",
                   data.get("retention_registers",[]))
    db.executemany("INSERT INTO memory_task_only VALUES (?,1)",[(k,) for k in data.get("task_only",[])])
    db.execute("""UPDATE memory_task_only SET inactive=NOT EXISTS(
        SELECT 1 FROM project_entries e JOIN projects p ON p.id=e.task_id AND p.user_id=e.user_id
        WHERE e.kind='link' AND e.ref_id=memory_task_only.memory_id AND p.status!='done' AND p.user_id='local')""")
    from .retention_exchange import seed_legacy
    seed_legacy(db)
    restore_references(db,prior,data)
    return filtered


def restore_references(db, prior, data):
    # Restored records are provisional until checked against the cloud.
    existing={r["id"]:r for r in prior["rows"]}
    restored=dict(prior["restored"])
    archive=data["reference_archive"] if data["format"]>=6 else {}
    incoming={r["id"]:r for r in archive.get("rows",[])}
    origins=archive.get("restored",{})
    sources,blocked=reference_catalog.legacy_documents(db)
    known={}
    for ident,source in sources.items():
        row=reference_archive.validate(source)
        known[ident]=reference_catalog.sha(reference_archive.dump({k:v for k,v in row.items() if k!="updated_at"}))
        incoming.setdefault(ident,row)
    for ident in blocked:
        known[ident]="excluded"
        incoming.pop(ident,None)
    for ident,row in sorted(incoming.items()):
        old=existing.get(ident)
        if old is None:
            existing[ident]=row
            restored[ident]=origins.get(ident,ident)
        elif not old.get("deleted") and not row.get("deleted") and old!=row:
            # Preserve a differing backup body, without overwriting the live
            # revision or creating duplicate conflict copies on repeat restore.
            if {k:v for k,v in old.items() if k!="updated_at"}=={k:v for k,v in row.items() if k!="updated_at"}:
                continue
            copy_id=reference_catalog.sha("backup-reference/"+ident+"/"+reference_archive.digest(row))[:32]
            if copy_id not in existing:
                existing[copy_id]=dict(row,id=copy_id)
                restored[copy_id]=origins.get(ident,ident)
    if existing or known:
        expected=[existing[k] for k in sorted(existing)]
        reference_archive._persist(db,prior,known,expected,prior["rev"],prior["base"],restored=restored)
        if reference_archive.read(db)["rows"]!=expected:
            raise Problem(409,"Reference restore verification failed")



class Vault:
    def __init__(self, library):
        self.lib = library
        self.home = library.path.parent / (library.path.name + ".restore")
        self.local = self.home / "versions"
        self.settings = self.home / "destination.bin"
        self.lock = threading.RLock()
        self.secret = secrets.token_bytes(32)
        self.error = None

    @contextmanager
    def guard(self):
        # Desktop, MCP and mobile requests may be handled by different processes.
        if sys.platform != "win32":
            yield
            return
        import msvcrt
        self.home.mkdir(parents=True, exist_ok=True)
        with (self.home / "backup.lock").open("a+b") as f:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

    def destination(self):
        if not self.settings.exists():
            return None
        return json.loads(protect(self.settings.read_bytes(), True))

    def save_local(self, clear):
        history = versions(self.local)
        if history:
            try:
                if protect(history[0].read_bytes(), True) == clear:
                    return False
            except (Problem, OSError):
                pass
        save_version(self.local, protect(clear))
        return True

    def sync(self, force=False):
        if sys.platform != "win32":
            return
        with self.lock:
            try:
                with self.guard():
                    with Store.connection(self.lib) as db:
                        db.execute("BEGIN")
                        clear = snapshot(db)
                    changed = self.save_local(clear)
                    target = self.destination()
                    if target and (force or changed or target.get("last") != hashlib.sha256(clear).hexdigest()
                                   or not versions(Path(target["folder"]))):
                        self.send(clear, target)
                self.error = None
            except Exception:
                # A disconnected drive or locked destination must not undo a successful write.
                self.error = "备份未全部完成。请检查磁盘空间、目录和 Windows 账户后重试。"

    def send(self, clear, target):
        folder = Path(target["folder"])
        if not folder.is_dir():
            raise Problem(409, "找不到备份目录，请重新连接设备。")
        save_version(folder, seal(clear, bytes.fromhex(target["salt"]), bytes.fromhex(target["key"])))
        target["last"] = hashlib.sha256(clear).hexdigest()
        write_file(self.settings,protect(dump(target)))

    def info(self):
        try:
            target = self.destination()
        except (OSError, ValueError, Problem):
            target = None
            self.error = "无法读取自动备份设置，请重新设置目录。"
        warning = self.error
        if target and not Path(target["folder"]).is_dir():
            warning = "自动备份目录不可用。重新连接后，请点「立即备份」补存最新版本。"
        return dict(local=[dict(id=p.name, time=p.stat().st_mtime) for p in versions(self.local)],
                    windows=sys.platform=="win32", folder=target["folder"] if target else None,
                    onedrive=os.environ.get("OneDrive"), error=warning)

    def dispatch(self, method, path, body):
        with self.lock:
            try:
                if path in ("/backup/enable","/backup/disable"):
                    with self.guard():
                        return self.handle(method, path, body)
                return self.handle(method, path, body)
            except Problem:
                raise
            except OSError:
                raise Problem(409, "无法读写备份文件，请检查目录与剩余空间。") from None
            except (ValueError, TypeError, KeyError, OverflowError, RecursionError, sqlite3.IntegrityError):
                raise Problem(400, "备份格式无效，原记忆未改动。") from None

    def handle(self, method, path, body):
        if method == "GET" and path == "/backup":
            return self.info()
        if method != "POST":
            raise Problem(404, "接口不存在")
        if path == "/backup/disable":
            self.settings.unlink(missing_ok=True)
            self.error = None
            return self.info()
        if path == "/backup/retry":
            self.sync(force=True)
            return self.info()
        if path in ("/backup/export","/backup/enable"):
            salt = os.urandom(16)
            key = derive(body.get("password"),salt)
            with Store.connection(self.lib) as db:
                db.execute("BEGIN")
                clear = snapshot(db)
            if path == "/backup/export":
                return dict(file=base64.b64encode(seal(clear,salt,key)).decode())
            directory = Path(string(body,"directory",1024))
            if sys.platform != "win32" or not directory.is_absolute() or not directory.is_dir():
                raise Problem(400, "请选择已存在的 Windows 文件夹。")
            folder = directory.resolve() / ("Shiyi-" + secrets.token_hex(6))
            folder.mkdir()
            target = dict(folder=str(folder),salt=salt.hex(),key=key.hex())
            self.send(clear, target)
            self.error = None
            return self.info()
        if path not in ("/backup/preview","/backup/restore"):
            raise Problem(404, "接口不存在")
        if "local" in body:
            name = string(body,"local",100)
            if not NAME.fullmatch(name) or self.local / name not in versions(self.local):
                raise Problem(400, "请选择有效的本机还原点。")
            clear = protect((self.local / name).read_bytes(),True)
        else:
            clear = unlock(base64.b64decode(body["file"],validate=True),body.get("password"))
        data, count = validate(self.lib, clear)
        restore = path.endswith("/restore")
        with Store.connection(self.lib, write=restore) as db:
            if not restore:
                db.execute("BEGIN")
            previous = snapshot(db)
            check = hmac.new(self.secret, hashlib.sha256(previous).digest()+hashlib.sha256(clear).digest(),
                             "sha256").hexdigest()
            if not restore:
                return dict(count=count,documents=len(data["notion_documents"]),confirm=check,
                            references=len([r for r in data.get("reference_archive",{}).get("rows",[]) if not r.get("deleted")]),
                            projects=len(data["projects"]),before_projects=db.execute("SELECT count(*) FROM projects").fetchone()[0],
                            before=db.execute("SELECT COUNT(*) FROM memories WHERE deleted=0").fetchone()[0])
            if not hmac.compare_digest(check, string(body,"confirm",64)):
                raise Problem(409, "记忆或备份已变更，请重新预览。")
            if db.execute("SELECT 1 FROM workspace_grants WHERE active=1").fetchone():
                raise Problem(409, "恢复前请先断开手机并撤销 AI 连接，避免新资料被现有连接读取。")
            if sys.platform == "win32":
                with self.guard():
                    self.save_local(previous)
            elif db.execute("SELECT 1 FROM memories UNION ALL SELECT 1 FROM projects LIMIT 1").fetchone():
                raise Problem(409, "非 Windows 设备仅支持恢复到空库。")
            filtered=apply_snapshot(self.lib, db, data)
            # Older archives retain exact byte verification of their base
            # schema. Format 6 also verifies the base tables, while independent
            # references are checked against their non-destructive merged result.
            unchanged = snapshot(db,include_references=False)==clear if data["format"]<6 and not filtered else all(
                [dict(r) for r in db.execute(f"SELECT {cols} FROM {table} WHERE "+
                    ("memory_id IN (SELECT id FROM memories WHERE user_id='local' AND deleted=0)" if table=="notion_documents" else "user_id='local'")+" ORDER BY rowid")]==data[table]
                for table,cols in TABLES.items())
            if not unchanged:
                raise Problem(409, "还原校验未通过，本次操作已撤回。")
        self.sync()
        return dict(restored=count)
