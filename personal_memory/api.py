import argparse
import hmac
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .coverage import coverage, requirements_for
from .retrieval import TASKS, options, search
from .store import Problem, Store


ROLES = {"reader", "writer", "owner"}


def make_server(path, clients, port=8765, semantic=None, semantic_threshold=0.87):
    if not isinstance(clients, dict) or not clients:
        raise ValueError("configure at least one client")
    for token, client in clients.items():
        if (not isinstance(token, str) or not token or not isinstance(client, dict)
                or any(not isinstance(client.get(key), str) or not client[key].strip()
                       for key in ("app", "user", "role")) or client["role"] not in ROLES):
            raise ValueError("invalid client configuration")
    entries = [(token.encode(), client.copy()) for token, client in clients.items()]
    vectorizer = semantic if hasattr(semantic, "database_id") else None
    store = Store(path, clients, vectorizer)

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *_):
            # Request metadata can expose personal queries.
            pass

        def body(self):
            try:
                data = json.loads(self.raw_body)
                if not isinstance(data, dict):
                    raise Problem(400, "request body must be a JSON object")
                return data
            except (UnicodeError, ValueError, RecursionError):
                raise Problem(400, "body must be valid JSON") from None

        def dispatch(self):
            method = self.command
            path = urlsplit(self.path).path
            header = self.headers.get("Authorization", "").encode()
            client = next((value for token, value in entries
                           if hmac.compare_digest(header, b"Bearer " + token)), None)
            if client is None:
                raise Problem(401, "valid client token required")
            is_owner = client["role"] == "owner"
            if path == "/topics" and method in ("GET", "POST"):
                if not is_owner:
                    raise Problem(403, "owner access required")
                if method == "GET":
                    return 200, {"topics": store.list_topics(client)}
                created, topic = store.register_topic(client, self.body())
                return (201 if created else 200), topic
            if path.startswith("/topics/") and path.endswith("/aliases") and path.count("/") == 3:
                if method in ("POST", "DELETE"):
                    if not is_owner:
                        raise Problem(403, "owner access required")
                    created, result = store.edit_alias(client, path.split("/")[2], self.body(), remove=method == "DELETE")
                    return (201 if created else 200), result
            if path.startswith("/topics/") and path.count("/") == 2 and method == "DELETE":
                if not is_owner:
                    raise Problem(403, "owner access required")
                return 200, store.drop_topic(client, path.rsplit("/", 1)[1])
            if path == "/memories":
                if method == "GET":
                    if not is_owner:
                        raise Problem(403, "owner access required")
                    return 200, {"memories": store.list(client)}
                if method == "POST":
                    if client["role"] == "reader":
                        raise Problem(403, "write access required")
                    created, memory = store.create(self.body(), client)
                    return (201 if created else 200), memory
            if path == "/coverage" and method == "POST":
                data, topic_id = store.query_topic(self.body(), client)
                rows = store.coverage_records(client, *requirements_for(data), topic_id=topic_id)
                return 200, coverage(rows, data)
            if path == "/search" and method == "POST":
                data, topic_id = store.query_topic(self.body(), client)
                query, topic, task, strategy, limit, search_field = options(data)
                if strategy != "keyword" and semantic is None:
                    raise Problem(503, "semantic model not configured")
                scores = None
                if strategy == "keyword" or vectorizer is not None:
                    rows, scores = store.indexed_records(client, topic, query, TASKS[task], limit,
                                                         strategy, semantic_threshold, topic_id=topic_id,
                                                         search_field=search_field)
                else:
                    rows = store.semantic_records(client, topic, query, topic_id=topic_id, search_field=search_field)
                result = search(rows, data, semantic, semantic_threshold, scores)
                return 200, {"evidence": result}
            if path.startswith("/memories/") and path.count("/") == 2:
                item = path.rsplit("/", 1)[1]
                if method == "GET":
                    return 200, store.get(item, client)
                if method in ("PATCH", "DELETE"):
                    if not is_owner:
                        raise Problem(403, "owner access required")
                    return 200, store.edit(item, self.body(), client, delete=method == "DELETE")
            raise Problem(404, "endpoint not found")

        def handle_request(self):
            try:
                # Consume a bounded body before replying, even when access is denied.
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get("Transfer-Encoding") or not 0 <= size <= 65536:
                    raise Problem(400, "invalid request body length")
                self.raw_body = self.rfile.read(size)
                status, data = self.dispatch()
            except Problem as error:
                status, data = error.status, {"error": str(error)}
                if error.issue is not None:
                    data["issue"] = error.issue
            except (ValueError, UnicodeError):
                status, data = 400, {"error": "invalid request"}
            result = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(result)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(result)

        do_GET = do_POST = do_PATCH = do_DELETE = handle_request

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description="Run the local personal memory service.")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--clients", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--embedding-dir", type=Path)
    parser.add_argument("--semantic-threshold", type=float, default=0.87)
    args = parser.parse_args()
    if not 0 < args.semantic_threshold <= 1:
        parser.error("--semantic-threshold must be in (0, 1]")
    semantic = None
    if args.embedding_dir:
        from .embeddings import LocalE5

        try:
            semantic = LocalE5(args.embedding_dir)
        except (ImportError, OSError) as error:
            parser.error(f"cannot load embedding model: {error}")
    clients = json.loads(args.clients.read_text(encoding="utf-8-sig"))
    with make_server(args.db, clients, args.port, semantic, args.semantic_threshold) as server:
        print(f"Personal memory service listening on http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
