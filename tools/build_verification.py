"""Build the standalone Auth landing page with a fixed, public Supabase project."""
import argparse
import base64
import hashlib
import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "supabase/verification/index.html"


def render(project):
    if not re.fullmatch(r"[a-z0-9]{20}:sb_publishable_[a-zA-Z0-9_-]{12,200}", project):
        raise ValueError("Expected project ref and publishable key only")
    html = SOURCE.read_text(encoding="utf-8")
    if html.count("const project = ''") != 1 or html.count("default-src 'none';") != 1:
        raise ValueError("Unexpected verification template")
    origin = "https://" + project.split(":")[0] + ".supabase.co"
    html = html.replace("const project = ''", f"const project = '{project}'")
    html = html.replace("default-src 'none';", f"default-src 'none'; connect-src {origin};")
    script, = re.findall(r"<script>(.*?)</script>", html, re.S)
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    return re.sub(r"sha256-[^']+", "sha256-" + digest, html, count=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New output directory outside the source tree")
    parser.add_argument("project", help="Public project-ref:sb_publishable_…")
    args = parser.parse_args()
    result = render(args.project)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "index.html").write_text(result, encoding="utf-8")
