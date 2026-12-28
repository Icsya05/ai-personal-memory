import math
import re
from datetime import date
from .context import direct_practice, direct_text_score, patterns
from .transfer import GUIDE
from .index import required_method_terms, required_text_terms, terms

from .store import Problem, choice, string


TASKS = {
    "general": (),
    "explain": ("skill", "goal", "background", "exercise", "experience"),
    "plan": ("goal", "skill", "time", "constraint", "decision", "background", "exercise"),
}
STRATEGIES = ("keyword", "semantic", "hybrid")


def options(data):
    unknown_fields = data.keys() - {"query", "task", "topic", "limit", "strategy", "search_field"}
    if unknown_fields:
        raise Problem(400, "unknown search field", code="unknown_field", fields=sorted(unknown_fields))
    query = string(data, "query", 2000)
    topic = string(data, "topic", 150).casefold() if "topic" in data else None
    task = choice(data, "task", TASKS, "general")
    strategy = choice(data, "strategy", STRATEGIES, "keyword")
    search_field = choice(data, "search_field", ("text", "method"), "text")
    limit = data.get("limit", 6)
    if type(limit) is not int or not 1 <= limit <= 20:
        raise Problem(400, "limit must be an integer between 1 and 20", code="invalid_value", fields=("limit",))
    return query, topic, task, strategy, limit, search_field


def search(records, data, semantic=None, semantic_threshold=0.87, vector_scores=None, *, prefer_practice=False):
    query, topic, task, strategy, limit, search_field = options(data)
    by_method = search_field == "method"
    if strategy != "keyword" and semantic is None and vector_scores is None:
        raise Problem(503, "semantic model not configured")

    eligible = [row for row in records if row["subject"] == "self" and (not by_method or row.get("method"))
                and (topic is None or topic == row["topic"].casefold())]
    scores = [None] * len(eligible)
    if vector_scores is not None:
        scores = [vector_scores.get(row["id"]) for row in eligible]
    elif eligible and strategy != "keyword":
        passages = [row["method"] if by_method else f'{row["topic"]}。{row["text"]}' for row in eligible]
        scores = semantic(query, passages)
        if len(scores) != len(eligible) or not all(math.isfinite(score) for score in scores):
            raise Problem(503, "semantic model returned invalid scores")

    query_terms = terms(query)
    actions = patterns(query) if by_method else set()
    min_terms = required_method_terms(query_terms) if by_method else required_text_terms(query)
    today = date.today()
    candidates = []
    for row, similarity in zip(eligible, scores):
        if by_method:
            same_topic = False
            shared = sorted(actions & patterns(row["method"]))
            if query.strip() in GUIDE and not shared:
                continue
            keyword_score = len(terms(row["method"]) & query_terms)
            if shared:
                keyword_score += 12
        else:
            candidate_topic = row["topic"].casefold()
            same_topic = row.get("topic_match") or candidate_topic in query.casefold() or candidate_topic == topic
            keyword_score = 3 * len(terms(candidate_topic) & query_terms) + len(terms(row["text"]) & query_terms)
            original = keyword_score
            if strategy == "hybrid":
                # Rerank only retrieved candidates. Require original lexical or vector evidence.
                text = row["text"]
                weight = 1 / math.sqrt(max(1, len(text) / 200))
                body = terms(text) & query_terms
                bonus = 0
                for alternatives in (("两两", "逐对", "成对"),
                                     ("偏好", "喜欢", "喜爱"), ("期限", "截止", "到期")):
                    if query_terms.intersection(alternatives) and any(word in text for word in alternatives):
                        bonus += 2
                if keyword_score >= min_terms or (similarity is not None and similarity >= semantic_threshold):
                    keyword_score += bonus + (weight - 1) * len(body)
                    if len(body) >= 2 and row["kind"] == "skill" and ("能" in query or "掌握" in query):
                        keyword_score += 1.5
        lexical = strategy != "semantic" and (same_topic or (keyword_score if by_method else max(original, keyword_score)) >= min_terms)
        vector = similarity is not None and similarity >= semantic_threshold
        if by_method and strategy == "hybrid" and not shared:
            # Similar embeddings alone often describe the setting, not the procedure.
            if not lexical and (similarity is None or similarity < 0.94):
                continue
            if actions and keyword_score < 3 and query.casefold() not in row["method"].casefold():
                continue
        if not by_method and strategy=="hybrid" and not same_topic and len(query_terms)>=12:
            # A stray topic fragment or generic embedding similarity is weak evidence
            # for a long question. Keep exact scopes and strong semantic matches.
            shared_words=(terms(row["text"]) | terms(candidate_topic)) & query_terms
            if len(shared_words)<3 and (similarity is None or similarity<0.93):
                continue
        if not lexical and not vector:
            continue
        rank = (int(same_topic) if strategy != "semantic" else 0,
                (min(keyword_score, 12) / 24 if lexical else 0)
                + (0.5 + max(0, similarity - semantic_threshold) if vector else 0))
        if by_method:
            reason = "做法相近，请核对原文" if vector else "做法关键词命中"
        else:
            reason = "关键词与向量均命中" if lexical and vector else ("向量相近，请核对原文" if vector else "主题或原文命中")
        output = dict(row)
        output.pop("topic_match", None)
        if by_method and shared:
            output["patterns"] = shared
            reason = "做法相通 · " + "、".join(shared) + "，请核对原文"
        output["reason"] = reason
        if row["kind"] == "exercise":
            days = (today - date.fromisoformat(row["occurred_on"])).days
            output["days_ago"] = days
            stage = re.match(r"^【(独立完成|提示后完成|仍有疑问|看过答案|过程记录)】", row["text"])
            if stage:
                output["stage"] = stage[1]
            # Dated evidence breaks ties only. Never infer mastery from a view.
            weight = {"独立完成": 3, "提示后完成": 1}.get(output.get("stage"), 0)
            rank += ((1 + weight) / (1 + max(days, 0)/90),)
        else:
            rank += (1.0,)
        candidates.append(((int(bool(shared)) if by_method else 0,) + rank, output))
    candidates.sort(key=lambda pair: pair[0], reverse=True)

    practice = None
    if prefer_practice and task == "explain" and not by_method:
        practice = next((row for _, row in candidates if direct_practice(query,row)), None)
        if practice:
            practice_score = direct_text_score(query,practice)
            identity = (practice["topic_id"],practice["fact_key"])
            if any(row["kind"] == "skill" and (row["topic_id"],row.get("fact_key")) != identity
                   and direct_text_score(query,row) > practice_score for _,row in candidates):
                practice = None
    result = [practice] if practice else []
    kinds = TASKS[task]
    for kind in kinds:
        if practice and kind == "exercise":
            continue
        match = next((row for _, row in candidates if row["kind"] == kind), None)
        if match:
            result.append(match)
    essential = {"explain": ("skill","goal"), "plan": ("goal","skill","time","constraint","decision")}
    if task == "general" or not set(essential[task]).issubset(row["kind"] for row in result):
        result.extend(row for _, row in candidates if task == "general" or row["kind"] == "unclassified")
    return result[:limit]
