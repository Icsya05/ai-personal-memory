"""One-way import of reviewed Notion records. Original pages stay owner-only."""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .notion_import import PAGE
from .store import Problem
from .workspace import Library, OWNER

PROFILE = {"本人要求":"preference", "偏好":"preference", "约束":"constraint", "目标":"goal",
           "背景事实":"background", "卡点":"skill", "能力证据":"skill", "项目经历":"experience",
           "方法效果":"experience", "当前进度":"experience"}
GROUPS = {"profile":"条目", "practice":"题目", "notes":"条目", "plans":"任务"}


def local_date(value):
    if not value:
        return None
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if date.tzinfo:
            date = date.astimezone(timezone(timedelta(hours=8)))
        return date.date().isoformat()
    except (ValueError, AttributeError):
        raise Problem(400, "Invalid source date") from None


def normalize(item):
    group, fields = item["group"], item["properties"]
    if group not in GROUPS or not PAGE.fullmatch(fields.get("url", "")):
        raise Problem(400, "Unknown source or invalid page URL")
    title = fields[GROUPS[group]]
    status = fields.get("状态")
    subject = "self"
    date = None
    method = None
    def lines(first, names):
        return "\n".join([first or title] + [f"{key}：{fields[key]}" for key in names if fields.get(key)])

    if group == "profile":
        kind = PROFILE.get(fields.get("记录类型"), "unclassified")
        if fields.get("记录类型") == "当前进度" and fields.get("主题") == "学习与能力":
            kind = "skill"
        if fields.get("主题") == "项目与经验" and fields.get("记录类型") == "本人要求":
            kind = "decision"
        if status != "有效" or fields.get("依据") in ("待核实", "暂定观察") or kind == "background":
            subject = "reference"
        date = fields.get("date:最后确认:start") or fields.get("date:记录日期:start")
        text = lines(fields.get("摘要"), ["适用范围","依据","掌握程度","提取状态","最近检查摘要"])
    elif group == "practice":
        kind = "exercise"
        date = fields.get("date:最近作答:start") or fields.get("date:首次讨论:start")
        if status != "有效" or fields.get("作答证据") == "未见作答":
            subject = "reference"
        text = lines(fields.get("题目摘要"), ["题干状态","作答证据"])
        if item.get("attempt"):
            text += "\n作答记录：" + item["attempt"]
        method = item.get("method")
        if method:
            text += "\n题目思路（不表示本人已掌握）：" + method
    elif group == "plans":
        kind = "task"
        text = lines(fields.get("目标"), ["状态","下一步","完成依据","优先级"])
        if fields.get("date:期限:start"):
            text += "\n期限：" + fields["date:期限:start"]
        if status not in ("进行中", "未开始"):
            subject = "reference"
    else:
        kind, subject = "knowledge", "reference"
        text = lines(fields.get("摘要") or item["body"][:300], ["学科","章节","类型"])
    if item.get("private"):
        subject = "reference"
    if not date:
        text += "\n日期按资料记录时间标注。"
    valid_until = fields.get("date:期限:start") if group=="plans" else fields.get("date:有效至:start")
    return dict(topic=title, text=text, occurred_on=local_date(date or fields.get("createdTime")),
                valid_until=local_date(valid_until), subject=subject, kind=kind,
                source_id=fields["url"], method=method, readers=[])


def import_catalog(library, items):
    counts = dict(created=0, attached=0, skipped=0)
    with library.connection(write=True) as db:
        if db.execute("SELECT 1 FROM workspace_grants WHERE active=1 AND scope='all_self'").fetchone():
            raise Problem(409, "Check active full access grants before importing")
        for item in items:
            data = normalize(item)
            old = db.execute("""SELECT id,deleted FROM memories
                                WHERE user_id=? AND app=? AND source_id=?""",
                             (OWNER["user"], OWNER["app"], data["source_id"])).fetchone()
            if old:
                if old["deleted"] or db.execute("SELECT 1 FROM notion_documents WHERE memory_id=?",
                                               (old["id"],)).fetchone():
                    counts["skipped"] += 1
                    continue
                counts["attached"] += 1
                record = old
            else:
                _, record = library.create(data, OWNER, transaction=db)
                counts["created"] += 1
            db.execute("INSERT INTO notion_documents VALUES (?,?,?,?)",
                       (record["id"], item["group"], json.dumps(item["properties"],ensure_ascii=False), item["body"]))
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args()
    print(import_catalog(Library(args.db), json.loads(args.file.read_text(encoding="utf-8-sig"))))
