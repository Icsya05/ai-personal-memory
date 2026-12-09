import re

from .store import Problem, choice, string


TASKS = {
    "general": (),
    "explain": ("skill", "goal"),
    "plan": ("goal", "skill", "time", "constraint", "decision"),
}


def terms(text):
    pieces = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text.casefold())
    return {part[i:i+2] for part in pieces for i in range(max(1, len(part)-1))}


def search(records, data):
    if data.keys() - {"query", "task", "topic", "limit"}:
        raise Problem(400, "unknown search field")
    query = string(data, "query", 2000).casefold()
    topic = string(data, "topic", 150).casefold() if "topic" in data else None
    task = choice(data, "task", TASKS, "general")
    limit = data.get("limit", 6)
    if type(limit) is not int or not 1 <= limit <= 20:
        raise Problem(400, "limit must be an integer between 1 and 20")
    query_terms = terms(query)
    candidates = []
    for row in records:
        if row["subject"] != "self":
            continue
        candidate_topic = row["topic"].casefold()
        if topic is not None and topic != candidate_topic:
            continue
        same_topic = candidate_topic in query or candidate_topic == topic
        text_matches = len(terms(row["text"]) & query_terms)
        score = 3 * len(terms(row["topic"]) & query_terms) + text_matches
        if same_topic or score >= 2:
            candidates.append((row, 100 * same_topic + score))
    candidates.sort(key=lambda pair: -pair[1])

    result = []
    used = set()
    for kind in TASKS[task]:
        match = next((row for row, _ in candidates if row["kind"] == kind), None)
        if match:
            result.append({**match, "reason": "当前任务需要此类信息，主题或原文与请求匹配"})
            used.add(match["id"])
    if task == "general" or len(used) < len(TASKS[task]):
        for row, _ in candidates:
            if row["id"] not in used and (task == "general" or row["kind"] == "unclassified"):
                result.append({**row, "reason": "主题或原文匹配，请核对内容及适用范围"})
    return result[:limit]
