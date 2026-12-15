"""Import reviewed personal Notion extracts locally. Never contact Notion or change its pages."""
import argparse
import json
import re
from pathlib import Path

from .store import Problem
from .workspace import Library, OWNER

FIELDS = {"url", "topic", "kind", "text", "occurred_on", "valid_until", "method", "fact_key"}
PAGE = re.compile(r"https://app\.notion\.com/p/[0-9a-f]{32}")


def import_rows(library, items, *, allow_shared=False):
    if not isinstance(items, list):
        raise Problem(400, "Expected a JSON array of reviewed Notion extracts")
    counts = {"created": 0, "skipped": 0}
    with library.connection(write=True) as db:
        if not allow_shared and db.execute(
                "SELECT 1 FROM workspace_grants WHERE active=1 AND scope='all_self' LIMIT 1").fetchone():
            raise Problem(409, "已有可读全部本人记忆的连接。确认共享范围后才能使用 --allow-shared。")
        for number, item in enumerate(items, 1):
            if not isinstance(item, dict) or item.keys() - FIELDS:
                raise Problem(400, f"Invalid fields in row {number}")
            data = dict(item)
            url = data.pop("url", None)
            if not isinstance(url, str) or not PAGE.fullmatch(url):
                raise Problem(400, f"Invalid Notion page URL in row {number}")
            # Include tombstones: never resurrect deleted rows or revert local edits.
            if db.execute("SELECT 1 FROM memories WHERE user_id=? AND app=? AND source_id=?",
                          (OWNER["user"], OWNER["app"], url)).fetchone():
                counts["skipped"] += 1
                continue
            data.update(source_id=url, subject="self", readers=[])
            library.create(data, OWNER, transaction=db)
            counts["created"] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--allow-shared", action="store_true",
                        help="Allow import with active connections that can search all current self records.")
    args = parser.parse_args()
    try:
        items = json.loads(args.file.read_text(encoding="utf-8-sig"))
        print(json.dumps(import_rows(Library(args.db), items, allow_shared=args.allow_shared)))
    except (Problem, OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
