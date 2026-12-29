"""Render a private build's default project without changing tracked assets."""
import json
import re
from pathlib import Path

MARKER = "const defaultProject=''"


def cloud_script(source, project_file):
    project = Path(project_file).read_text(encoding="utf-8-sig").strip()
    if not re.fullmatch(r"[a-z0-9]{20}:sb_publishable_[A-Za-z0-9_-]{12,200}", project):
        raise ValueError("Expected a project ref and public publishable key")
    script = source.decode("utf-8")
    if script.count(MARKER) != 1:
        raise ValueError("Unexpected default-project marker")
    return script.replace(MARKER, "const defaultProject=" + json.dumps(project), 1).encode("utf-8")
