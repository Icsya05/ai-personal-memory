"""Opt-in local network transport. The Android client pins the session certificate."""
import ipaddress
import json
import socket
import ssl
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .store import Problem


def addresses():
    networks = [ipaddress.ip_network(s) for s in ("192.168.0.0/16","10.0.0.0/8","172.16.0.0/12")]
    try:
        candidates = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    return sorted({row[4][0] for row in candidates
                   if any(ipaddress.ip_address(row[4][0]) in net for net in networks)})


def certificate(address):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization as codec
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Personal Memory")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=10))
            .not_valid_after(now+timedelta(days=7))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]), False)
            .sign(key, hashes.SHA256()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    pem = cert.public_bytes(codec.Encoding.PEM)
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "session.pem"
        file.write_bytes(key.private_bytes(codec.Encoding.PEM, codec.PrivateFormat.PKCS8, codec.NoEncryption()) + pem)
        context.load_cert_chain(str(file))
    return context, cert.fingerprint(hashes.SHA256()).hex(), pem.decode()


class Phone:
    def __init__(self, library):
        self.library = library
        self.lock = threading.Lock()
        self.server = self.app = None

    def close(self):
        with self.lock:
            if self.server:
                self.server.shutdown()
                self.server.server_close()
                self.server = None
                self.library.dispatch("DELETE", "/connections/" + self.app, {})
                self.app = None

    def open(self, data, address):
        import qrcode
        context, fingerprint, self.pem = certificate(address)
        lib = self.library

        class Handler(BaseHTTPRequestHandler):
            timeout = 10
            def log_message(self, *_):
                pass

            def do_POST(self):
                status = 200
                try:
                    auth = self.headers.get("Authorization", "")
                    if self.headers.get("Origin") or not auth.startswith("Bearer "):
                        raise Problem(403, "forbidden")
                    client = lib.authorize(auth[7:])
                    if client["app"] != grant["id"]:
                        raise Problem(403, "not paired")
                    size = int(self.headers.get("Content-Length", -1))
                    if not 0 <= size <= 65536 or self.headers.get("Transfer-Encoding"):
                        raise Problem(400, "invalid size")
                    payload = json.loads(self.rfile.read(size))
                    if not isinstance(payload, dict):
                        raise Problem(400, "invalid data")
                    if self.path == "/list":
                        from .index import scope
                        from datetime import date
                        from .store import public
                        where, args = scope(client, date.today().isoformat(), None)
                        with lib.connection() as db:
                            rows = [public(row) for row in db.execute(
                                "SELECT m.* FROM memories m WHERE "+where+" ORDER BY updated_at DESC LIMIT 500", args)]
                        result = {"memories":rows,"role":client["role"]}
                        lib.used(client, "list")
                    elif self.path == "/search":
                        result = lib.recall(client, payload)
                        lib.used(client,"recall")
                    elif self.path == "/write" and client["role"] == "writer":
                        if payload.get("subject")!="self" or payload.keys() & {"readers","replaces","topic_id"}:
                            raise Problem(400,"invalid phone write")
                        created, row = lib.create(payload, client)
                        result = {"created":created,"id":row["id"],"superseded":row["superseded"]}
                        lib.used(client,"remember")
                    else:
                        raise Problem(403,"not allowed")
                except Problem as exc:
                    status, result = exc.status, {"error":str(exc)}
                except (ValueError, UnicodeError, RecursionError):
                    status, result = 400, {"error":"invalid input"}
                raw = json.dumps(result, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header("Content-Type","application/json; charset=utf-8")
                self.send_header("Content-Length",str(len(raw)))
                self.send_header("Cache-Control","no-store")
                self.end_headers()
                self.wfile.write(raw)

        class SecureServer(ThreadingHTTPServer):
            def get_request(self):
                conn, remote = super().get_request()
                conn.settimeout(10)
                return context.wrap_socket(conn, server_side=True, do_handshake_on_connect=False), remote

        with self.lock:
            if self.server:
                raise Problem(409,"已有手机连接，请先关闭原连接")
            server = SecureServer((address, 0), Handler)
            try:
                grant = lib.grant(data)
                token = grant["config"]["env"]["MEMORY_TOKEN"]
                code = f"https://{address}:{server.server_port}|{fingerprint}|{token}"
                qr = qrcode.QRCode(border=3)
                qr.add_data(code)
                matrix = qr.get_matrix()
                threading.Thread(target=server.serve_forever,daemon=True).start()
            except Exception:
                server.server_close()
                raise
            self.server, self.app = server, grant["id"]
            return {"id":self.app,"code":code,"matrix":matrix}
