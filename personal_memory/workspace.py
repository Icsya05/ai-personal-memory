"""A local, per-launch owner session and persistent, revocable MCP grants."""
import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import time
import webbrowser
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from uuid import uuid4

from . import backup, cloud, context, index, phone, updates
from .retrieval import TASKS, options, search
from .store import Problem, Store, choice, now, string

from . import projects

OWNER = {"user": "local", "app": "owner", "role": "owner"}
WEB = Path(__file__).with_name("web")
RULES = WEB.parent.parent / "docs/guide/shiyi-memory-rules.txt"
ASSETS = {"/reference-ui.js":("reference-ui.js","text/javascript"),"/reference-ui.css":("reference-ui.css","text/css"),
          "/memory-rules.js": ("memory-rules.js","text/javascript"),
          "/shiyi-memory-rules.txt": (RULES,"text/plain; charset=utf-8"),
          "/task-corridor.webp": ("task-corridor.webp","image/webp"),
          "/task-portrait.css": ("task-portrait.css","text/css"),
          "/projects.js": ("projects.js","text/javascript"), "/projects.css": ("projects.css","text/css"),
          "/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/cloud.js": ("cloud.js", "application/javascript"), "/cloud.css": ("cloud.css", "text/css"),
          "/vault.js": ("vault.js", "application/javascript"), "/update.js": ("update.js", "application/javascript"),
          "/style.css": ("style.css", "text/css"), "/logo.svg": ("logo.svg", "image/svg+xml")}


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Library(Store):
    def __init__(self, path):
        super().__init__(path, {})
        self.search_lock = Lock()
        self.cloud_lock = Lock()
        directory = Path(sys.executable).parent / "models" / "e5-small" if getattr(sys, "frozen", False) else None
        self.model_dir = directory if directory and (directory / "model.onnx").is_file() else None
        with self.connection(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS workspace_grants (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, scope TEXT NOT NULL,
                digest TEXT UNIQUE, active INTEGER NOT NULL DEFAULT 1)""")

            db.execute("""CREATE TABLE IF NOT EXISTS notion_documents (
                memory_id TEXT PRIMARY KEY, section TEXT NOT NULL, properties TEXT NOT NULL, body TEXT NOT NULL)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS purge_notion AFTER UPDATE OF deleted ON memories
                WHEN NEW.deleted=1 BEGIN DELETE FROM notion_documents WHERE memory_id=NEW.id; END""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(workspace_grants)")}
            if "task_access" not in columns:
                db.execute("ALTER TABLE workspace_grants ADD COLUMN task_access INTEGER NOT NULL DEFAULT 0 CHECK(task_access IN (0,1))")
            if "reference_access" not in columns:
                db.execute("ALTER TABLE workspace_grants ADD COLUMN reference_access INTEGER NOT NULL DEFAULT 0 CHECK(reference_access IN (0,1))")
            if "last_used_at" not in columns:
                db.execute("ALTER TABLE workspace_grants ADD COLUMN last_used_at TEXT")
                db.execute("ALTER TABLE workspace_grants ADD COLUMN last_tool TEXT")

            db.execute("CREATE TABLE IF NOT EXISTS vault_revision (id INTEGER PRIMARY KEY, n INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO vault_revision VALUES (1,0)")
            db.execute("CREATE TABLE IF NOT EXISTS restore_pending (id TEXT PRIMARY KEY)")
            db.execute("""CREATE TRIGGER IF NOT EXISTS restore_self AFTER UPDATE OF subject ON memories
                WHEN NEW.subject='self' AND OLD.subject!='self' AND NEW.user_id='local'
                BEGIN INSERT OR IGNORE INTO restore_pending VALUES (NEW.id); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS cancel_restore AFTER UPDATE OF deleted,subject ON memories
                WHEN NEW.deleted=1 OR NEW.subject!='self'
                BEGIN DELETE FROM restore_pending WHERE id=NEW.id; END""")
            projects.initialize(db)
            from . import task_retention
            task_retention.initialize_projects(db)
            cloud.task_cloud.initialize(db)
            from . import reference_archive
            reference_archive.initialize(db)
            for table in backup.TABLES:
                for op in ("INSERT","UPDATE","DELETE"):
                    db.execute(f"""CREATE TRIGGER IF NOT EXISTS vault_{table}_{op} AFTER {op} ON {table}
                                   BEGIN UPDATE vault_revision SET n=n+1 WHERE id=1; END""")
        self.vault = backup.Vault(self)

    @contextmanager
    def connection(self, write=False):
        track = write and hasattr(self, "vault")
        with super().connection(write) as db:
            if track:
                revision = db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0]
            yield db
            changed = track and db.execute("SELECT n FROM vault_revision WHERE id=1").fetchone()[0] != revision
        if changed:
            self.vault.sync()

    def prepare_model(self):
        if self.vectorizer is None and self.model_dir:
            from .embeddings import LocalE5
            try:
                self.vectorizer = LocalE5(self.model_dir)
            except Exception:
                # A missing runtime or invalid optional model must not prevent keyword lookup.
                self.model_dir = None

    def recall(self, client, data, *, prefer_practice=False):
        data = dict(data)
        cue = string(data,"method",300) if "method" in data else None
        data.pop("method",None)
        analogy = data.get("task") == "analogy"
        if analogy:
            data.update(task="general",search_field="method")
        data, topic_id = self.query_topic(data, client)
        query, topic, task, _, limit, field = options(data)
        if analogy and (not cue or cue in context.GUIDE):
            direct = context.question_patterns(query)
            if cue and direct and cue not in direct:
                from .transfer import CONFLICT
                return {"evidence": [], "strategy": "keyword", "recall_hint": CONFLICT}
            if not cue and len(direct) == 1:
                cue = next(iter(direct))
        if field=="method" and cue:
            query=data["query"]=cue
        practice_query=query if prefer_practice and task=="explain" and field=="text" else None
        with self.search_lock:
            named_method = field == "method" and query.strip() in context.GUIDE
            if not named_method:
                self.prepare_model()
            strategy = "hybrid" if not named_method and self.vectorizer is not None else "keyword"
            if strategy == "hybrid":
                # Edits by separate UI/MCP processes may have invalidated stored vectors.
                with self.connection(write=True) as db:
                    index.backfill_vectors(db, self.vectorizer)
            def find(request, purpose, channel):
                mode = "keyword" if channel == "method" and request.strip() in context.GUIDE else strategy
                rows, scores = self.indexed_records(client,topic,request,TASKS[purpose],limit,mode,
                                                    0.87,topic_id=topic_id,search_field=channel)
                config=dict(data,strategy=mode,query=request,task=purpose,search_field=channel)
                return search(rows,config,vector_scores=scores,
                              prefer_practice=bool(practice_query and channel=="text"))

            result=find(query,task,field)
            related=[]
            if field=="text" and (cue or context.patterns(query)):
                related=find(cue or query,"general","method")
                if not cue:
                    related=[r for r in related if r.get("patterns")]
            with self.connection() as db:
                db.execute("BEGIN")
                result=context.enrich(db,client,result,task,limit,topic,TASKS[task],practice_query=practice_query)
                if field == "text":
                    result=context.preference_context(db,client,result,limit,topic)
                protected=set()
                if practice_query and result and context.direct_practice(practice_query,result[0]):
                    exercise=result[0]
                    protected.add(exercise["id"])
                    if len(result)>1:
                        next_row=result[1]
                        if (next_row["kind"]=="skill" and next_row["topic_id"]==exercise["topic_id"]
                                and next_row["fact_key"]==exercise["fact_key"]):
                            protected.add(next_row["id"])
                if related:
                    context.annotate(db,client,related,context.date.today())
                # When a record matched both channels, keep its stronger method evidence.
                if related and related[0]["id"] not in protected and (related[0].get("patterns") or cue):
                    bridge=related[0]
                    result=[r for r in result if r["id"]!=bridge["id"]]
                    position=0 if task=="general" else max(len(protected),min(len(result),limit-1))
                    result.insert(position,bridge)
                seen={r["id"] for r in result}
                result=(result+[r for r in related if r["id"] not in seen])[:limit]
        response={"evidence":result,"strategy":strategy}
        if field=="text" and not cue and not any(r.get("patterns") for r in result):
            response["recall_hint"]=("需要跨场景举例时，由助手自行提炼要解决的问题、动作和限制，"
                                     "再用 task=analogy 和 method 查询一次。不要要求用户回忆旧例。")
        return response

    def used(self, client, tool):
        # Keep a single status per connection, without the query or returned evidence.
        with self.connection(write=True) as db:
            db.execute("UPDATE workspace_grants SET last_used_at=?, last_tool=? WHERE id=? AND active=1",
                       (now(), tool, client["app"]))

    def grants(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,name,role,scope,active,last_used_at,last_tool,reference_access,task_access FROM workspace_grants")]

    def apps_for(self, user):
        return {r["id"] for r in self.grants() if r["active"]}

    def authorize(self, token):
        with self.connection() as db:
            row = db.execute("SELECT id,role,scope,reference_access,task_access FROM workspace_grants WHERE active=1 AND digest=?",
                             (digest(token),)).fetchone()
            if row is None:
                raise Problem(403, "Connection has been revoked or is invalid")
            return dict(user="local", app=row["id"], role=row["role"], scope=row["scope"],reference_access=bool(row["reference_access"]),task_access=bool(row["task_access"]))

    def grant(self, body):
        name = string(body, "name", 40)
        role = choice(body, "role", ("reader", "writer"), None)
        scope = choice(body, "scope", ("selected", "all_self"), None)
        reference_access=body.get("reference_access",False);task_access=body.get("task_access",False)
        if type(reference_access) is not bool or type(task_access) is not bool:raise Problem(400,"Invalid AI domain scope")
        app, token = uuid4().hex, secrets.token_urlsafe(32)
        with self.connection(write=True) as db:
            if db.execute("SELECT 1 FROM workspace_grants WHERE active=1 AND name=?", (name,)).fetchone():
                raise Problem(409, "已有同名连接。若遗失旧配置，请取消并在 AI 连接列表撤销同名连接，再用原名重建并替换客户端配置。"
                                   "原记忆会保留，指定的记忆和长任务须重新授权。若要保留旧连接，请另取名称。")
            db.execute("INSERT INTO workspace_grants (id,name,role,scope,digest,reference_access,task_access) VALUES (?,?,?,?,?,?,?)",
                       (app, name, role, scope, digest(token),int(reference_access),int(task_access)))
        if getattr(sys, "frozen", False):
            command = Path(sys.executable).with_name("MemoryMCP.exe")
            stable = command.parent.parent / "MemoryMCP.exe"
            marker = stable.parent / "active-version.txt"
            if stable.is_file() and marker.is_file():
                try:
                    current=marker.read_text(encoding="utf-8").strip()
                    updates.version_key(current)
                    installed = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / "Shiyi"
                    if stable.parent.resolve() == installed.resolve() and (stable.parent / current / "MemoryMCP.exe").is_file():
                        command=stable
                except (ValueError,OSError):
                    pass
            args = []
        else:
            command = Path(sys.executable)
            if command.name.lower() == "pythonw.exe":
                command = command.with_name("python.exe")
            args = [str(Path(__file__).resolve().parents[1] / "memory_mcp.py")]
        return {"id": app, "config": {"command": str(command), "args": args + [str(self.path)],
                                        "env": {"MEMORY_TOKEN": token}}}

    def dispatch(self, verb, path, data):
        if (verb,path) in (("POST","/projects/memory-create"),("POST","/projects/memory-retention")):
            from . import task_retention
            return (task_retention.create_linked if path.endswith("memory-create") else task_retention.set_policy)(self,data)
        if path=="/projects" or path.startswith("/projects/"):
            return projects.dispatch(self,verb,path,data)
        if path.startswith("/cloud/"):
            return cloud.dispatch(self,verb,path,data)
        if path == "/backup/restore":
            with self.cloud_lock:
                if cloud.session(self).get("key"):
                    raise Problem(409, "请先退出云同步再恢复本机备份")
                return self.vault.dispatch(verb, path, data)
        if path == "/backup" or path.startswith("/backup/"):
            return self.vault.dispatch(verb, path, data)
        if (verb,path) in (("GET","/references/archive"),("POST","/references/save"),("POST","/references/remove")):
            from . import reference_archive
            with self.connection(write=verb=="POST") as db:
                if verb=="GET":
                    db.execute("BEGIN")
                    return reference_archive.read(db)
                return reference_archive.save(db,data,remove=path.endswith("/remove"))
        if (verb,path)==("GET","/references/catalog"):
            from .reference_catalog import catalog
            with self.connection() as db:
                db.execute("BEGIN")
                return catalog(db)
        if (verb, path) == ("GET", "/state"):
            with self.connection() as db:
                db.execute("BEGIN")
                tasks = projects.listing(db)
                backlinks = projects.backlinks(db)
                retention_rows=list(db.execute("""SELECT t.memory_id,t.inactive FROM memory_task_only t
                    JOIN memories m ON m.id=t.memory_id WHERE m.user_id='local' AND m.deleted=0"""))
                task_only=[r["memory_id"] for r in retention_rows]
                task_inactive=[r["memory_id"] for r in retention_rows if r["inactive"]]
                documents = {row["memory_id"]: dict(group=row["section"], body=row["body"],
                             properties=json.loads(row["properties"])) for row in db.execute("""
                    SELECT d.* FROM notion_documents d JOIN memories m ON m.id=d.memory_id
                    WHERE m.user_id=? AND m.deleted=0""", (OWNER["user"],))}
            return {"memories": self.list(OWNER), "connections": self.grants(), "path": str(self.path),
                    "documents": documents, "projects":tasks, "task_links":backlinks, "task_only":task_only, "task_inactive":task_inactive, "backup_error": self.vault.error}
        if (verb, path) == ("GET", "/ping"):
            return {"ok": True}
        if (verb, path) == ("POST", "/recall"):
            return self.recall(OWNER, {"query": data.get("query"), "limit": 20})
        if (verb, path) == ("POST", "/connections"):
            return self.grant(data)
        if verb=="POST" and path.startswith("/connections/") and path.endswith(("/references","/tasks")):
            parts=path.split("/")
            enabled=data.get("enabled")
            if len(parts)!=4 or type(enabled) is not bool or set(data)!={"enabled"}:raise Problem(400,"Invalid AI domain scope")
            field={"references":"reference_access","tasks":"task_access"}[parts[3]]
            with self.connection(write=True) as db:
                changed=db.execute(f"UPDATE workspace_grants SET {field}=? WHERE id=? AND active=1",(int(enabled),parts[2])).rowcount
                if changed!=1:raise Problem(404,"Connection unavailable")
                if field=="task_access" and not enabled:
                    db.execute("DELETE FROM project_runs WHERE app=? AND task_id NOT IN (SELECT task_id FROM project_access WHERE app=?)",(parts[2],parts[2]))
            return {"ok":True}
        if verb == "DELETE" and path.startswith("/connections/"):
            with self.connection(write=True) as db:
                db.execute("UPDATE workspace_grants SET active=0,digest=NULL WHERE id=?", (path.split("/")[-1],))
            return {"revoked": True}
        if (verb, path) == ("POST", "/memories"):
            return self.create(dict(data, source_id=uuid4().hex), OWNER)[1]
        if verb in ("PATCH", "DELETE") and path.startswith("/memories/"):
            return self.edit(path.split("/")[-1], data, OWNER, delete=verb == "DELETE")
        raise Problem(404, "接口不存在")


def serve(path):
    library = Library(path.resolve())
    library.vault.sync()
    key = secrets.token_urlsafe(32)
    mobile = phone.Phone(library)
    updater = updates.UpdateService(WEB / "update-config.json", path.resolve().parent / "update-downloads")

    class WorkspaceServer(ThreadingHTTPServer):
        # data_version is comparable only across queries on the same connection.
        monitor = None

        def revision(self):
            with self.lock:
                return self.monitor.execute("PRAGMA data_version").fetchone()[0]

        def server_close(self):
            mobile.close()
            super().server_close()
            if self.monitor is not None:
                with self.lock:
                    self.monitor.close()

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *_):
            pass

        def respond(self, code, content, mime="application/json"):
            if not isinstance(content, bytes):
                content = json.dumps(content).encode()
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'self' https://*.supabase.co; object-src 'none'; "
                             "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(content)

        def route(self):
            try:
                host = "127.0.0.1:" + str(self.server.server_port)
                if self.headers.get("Host") != host or self.headers.get("Origin", "http://" + host) != "http://" + host:
                    raise Problem(403, "禁止跨站访问")
                if self.command == "GET" and self.path in ASSETS:
                    name, mime = ASSETS[self.path]
                    return self.respond(200, (WEB / name).read_bytes(), mime)
                if not secrets.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + key).encode()):
                    raise Problem(401, "请重新打开记忆库")
                size = int(self.headers.get("Content-Length", 0))
                maximum = 46*1024*1024 if self.path in ("/backup/preview","/backup/restore","/cloud/commit","/cloud/session","/cloud/taskcommit","/cloud/tasklinkcommit","/cloud/retentioncommit","/cloud/referencecommit","/references/save") else 65536
                if self.path in ("/projects/entry","/projects/extract"):
                    maximum = 17*1024*1024
                if not 0 <= size <= maximum or self.headers.get("Transfer-Encoding"):
                    raise Problem(400, "请求过大")
                data = json.loads(self.rfile.read(size)) if size else {}
                if not isinstance(data, dict):
                    raise Problem(400, "请求格式不正确")
                self.server.last_seen = time.monotonic()
                if self.path.startswith("/update/"):
                    return self.respond(200, updater.dispatch(self.command,self.path,data))
                if self.command == "GET" and self.path == "/phone":
                    return self.respond(200, {"addresses":phone.addresses(),"active":mobile.app})
                if self.command == "POST" and self.path == "/phone":
                    address = data.pop("address", "")
                    if address not in phone.addresses():
                        raise Problem(400, "请选择电脑所在局域网的地址")
                    try:
                        return self.respond(200, mobile.open(data,address))
                    except (OSError, ImportError):
                        raise Problem(503,"无法启动手机连接，请检查网络和组件")
                if self.command == "DELETE" and mobile.app and self.path == "/connections/"+mobile.app:
                    mobile.close()
                    return self.respond(200, {"revoked":True})
                if self.command == "GET" and self.path in ("/state", "/ping"):
                    revision = self.server.revision()
                    result = library.dispatch(self.command, self.path, data)
                    self.respond(200, dict(result, revision=revision))
                else:
                    self.respond(200, library.dispatch(self.command, self.path, data))
            except Problem as error:
                self.respond(error.status, {"error": str(error)})
            except (ValueError, RecursionError):
                self.respond(400, {"error": "请求格式不正确"})
            except sqlite3.Error:
                self.respond(503, {"error": "无法读写本机数据库，请检查磁盘或稍后重试"})

        do_GET = do_POST = do_PATCH = do_DELETE = route

    server = WorkspaceServer(("127.0.0.1", 0), Handler)
    server.lock = Lock()
    server.monitor = sqlite3.connect(library.path, check_same_thread=False)
    server.link = f"http://127.0.0.1:{server.server_port}/#{key}"
    server.last_seen = time.monotonic()
    return server


def _open_external(link):
    edge = Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe"
    if os.name == "nt" and edge.is_absolute() and edge.is_file():
        subprocess.Popen([str(edge), "--app=" + link])
    else:
        webbrowser.open(link)


def _legacy_browser(server,instance=None):
    """Recovery path for devices missing WebView2; not a hidden background window."""
    _open_external(server.link)
    if instance is not None:  # server is already serving on another thread
        while time.monotonic() - server.last_seen < 600:
            if instance.wait(1000):
                _open_external(server.link)
                server.last_seen=time.monotonic()
    else:
        server.timeout=3
        while time.monotonic() - server.last_seen < 600:
            server.handle_request()


def main():
    parser = argparse.ArgumentParser()
    folder = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PersonalMemory"
    parser.add_argument("--db", type=Path, default=folder / "memory.sqlite3")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--browser", action="store_true",help="Use the legacy external browser if WebView2 is unavailable.")
    args = parser.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    if os.name=="nt" and not args.no_browser:
        from .desktop_background import DesktopInstance,run_windows
        with DesktopInstance(args.db) as instance:
            if not instance.primary:
                return
            with serve(args.db) as server:
                thread=Thread(target=server.serve_forever,daemon=True)
                thread.start()
                try:
                    if not args.browser:
                        if run_windows(server,instance,args.db):
                            return
                        import ctypes
                        ctypes.windll.user32.MessageBoxW(None,"WebView2 无法启动，已切换到兼容浏览器模式。此模式不支持关闭窗口后自动同步。","拾忆",0x40)
                    _legacy_browser(server,instance)
                finally:
                    server.shutdown()
                    thread.join()
            return
    with serve(args.db) as server:
        if args.no_browser:
            print(server.link, flush=True)
            server.serve_forever()
            return
        _legacy_browser(server)


if __name__ == "__main__":
    main()
