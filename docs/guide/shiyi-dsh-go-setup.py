#!/usr/bin/env python3
"""DSH Go 1.7 local-engine setup for Shiyi; no third-party packages."""
import getpass
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import urllib.request
import warnings

NAME = "shiyi-mobile"
BEGIN = "# BEGIN SHIYI MANAGED"
END = "# END SHIYI MANAGED"

def validate_url(url):
    if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}/mcp", url):
        raise ValueError("Use the exact local 127.0.0.1 MCP address.")
    if not 1 <= int(url.split(":")[2].split("/")[0]) <= 65535:
        raise ValueError("Invalid port.")
    return url

def validate_header(header):
    if not re.fullmatch(r"Bearer [A-Za-z0-9._~-]{12,300}", header):
        raise ValueError("Paste the entire Authorization value including Bearer.")
    return header

def render(original, url, header):
    validate_url(url)
    validate_header(header)
    old = original.decode("utf-8")
    if not re.search(r"(?m)^-\s+\w+:", old) or old.rstrip().endswith("..."):
        raise ValueError("Unsupported profile format; unchanged.")
    if BEGIN in old or END in old:
        marker = re.compile(r"(?ms)^" + re.escape(BEGIN) + r"\n.*?^" + re.escape(END) + r"\n?\Z")
        if old.count(BEGIN) != 1 or old.count(END) != 1 or not marker.search(old):
            raise ValueError("Unexpected managed section; unchanged.")
        old = marker.sub("", old)
    if re.search(r"(?m)^\s*(?:-\s*)?(?:id|serverName):\s*['\"]?" + re.escape(NAME) + r"['\"]?\s*$", old):
        raise ValueError("An unmanaged Shiyi entry already exists; unchanged.")
    if not old.endswith("\n"):
        old += "\n"
    block = (
        BEGIN + "\n- insert:\n"
        "    - id: " + NAME + "\n"
        "      name: '@deepseek-ai/dsh-mcp-client'\n"
        "      config:\n"
        "        serverName: " + NAME + "\n"
        "        transport: streamable-http\n"
        "        url: " + json.dumps(url) + "\n"
        "        headers:\n"
        "          Authorization: " + json.dumps(header) + "\n" + END + "\n"
    )
    return (old + block).encode("utf-8")

def replace_profile(path, original, result):
    if path.is_symlink() or path.read_bytes() != original:
        raise ValueError("Profile changed; unchanged.")
    fd, backup_name = tempfile.mkstemp(prefix=path.name+".shiyi-backup-", dir=path.parent)
    backup = Path(backup_name)
    with os.fdopen(fd, "wb") as handle:
        handle.write(original)
        handle.flush()
        os.fsync(handle.fileno())
    fd, tmp_name = tempfile.mkstemp(prefix=path.name+".shiyi-tmp-", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(result)
            handle.flush()
            os.fsync(handle.fileno())
        if path.is_symlink() or path.read_bytes() != original:
            raise ValueError("Profile changed; unchanged.")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return backup

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def discover_tools(url, header):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    def rpc(ident, method, params):
        data = {"jsonrpc":"2.0","method":method,"params":params}
        if ident is not None: data["id"] = ident
        req = urllib.request.Request(url, data=json.dumps(data).encode("utf-8"),
            headers={"Authorization":header,"Content-Type":"application/json","Accept":"application/json, text/event-stream"},
            method="POST")
        with opener.open(req, timeout=8) as response:
            raw = response.read(65537)
        if ident is None: return None
        if len(raw) > 65536: raise ValueError("Unexpected response size.")
        msg = json.loads(raw)
        if msg.get("id") != ident or "error" in msg: raise ValueError("MCP returned an error.")
        return msg["result"]
    rpc(1,"initialize",{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"shiyi-guide","version":"1"}})
    rpc(None,"notifications/initialized",{})
    tools = {x["name"] for x in rpc(2,"tools/list",{})["tools"]}
    if "recall" not in tools: raise ValueError("Recall is not available.")
    return tools

def main():
    if not sys.stdin.isatty():
        raise SystemExit("An interactive terminal is required; nothing was changed.")
    path = Path.home()/".dsh"/"profiles"/"web"/"cordis.patch.yml"
    if not path.is_file() or path.is_symlink():
        raise SystemExit("DSH Go local-engine profile not found; use its own MCP settings. Nothing was changed.")
    try:
        original = path.read_bytes()
        url = validate_url(input("Paste Shiyi local MCP URL: ").strip())
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            header = validate_header(getpass.getpass("Paste full Authorization (hidden), then Enter: ").strip())
        result = render(original, url, header)
        names = discover_tools(url, header)
        print("Available tools:", ", ".join(sorted(names)))
        if "remember" in names:
            print("This grant includes writing. Only continue if you intended to permit writes.")
        else:
            print("Read-only memory connection.")
        if input("Update the local DSH Go profile? [y/N] ").strip().lower() != "y":
            raise SystemExit("Cancelled; nothing was changed.")
        backup = replace_profile(path, original, result)
        print("Profile updated. A private backup was retained:", backup.name)
        print("Restart the local DSH engine if required, then start a new chat.")
    except (OSError, ValueError, KeyError, TypeError, getpass.GetPassWarning, EOFError, KeyboardInterrupt) as exc:
        print("Setup stopped:", type(exc).__name__, "- check the local service and inputs. No credential printed.")
        raise SystemExit(1) from None

if __name__ == "__main__":
    main()
