"""Check whether a scoped task has the kinds of evidence it asks for."""
from .store import KINDS, Problem, fact_name, string


def requested(data, field, validate):
    values = data.get(field, [])
    if not isinstance(values, list) or len(values) > 12:
        raise Problem(400, f"{field} must be an array of up to 12 labels")
    names = [validate(value) for value in values]
    if len(names) != len(set(names)):
        raise Problem(400, f"{field} contains duplicate labels")
    return names


def kind_name(value):
    if not isinstance(value, str) or value not in KINDS or value == "unclassified":
        raise Problem(400, "invalid required kind")
    return value


def requirements_for(data):
    if data.keys() - {"topic", "required_kinds", "required_facts"}:
        raise Problem(400, "unknown coverage field")
    topic = string(data, "topic", 150).casefold()
    kinds = requested(data, "required_kinds", kind_name)
    facts = requested(data, "required_facts", fact_name)
    if not 1 <= len(kinds) + len(facts) <= 12:
        raise Problem(400, "request between 1 and 12 requirements")
    return topic, kinds, facts


def coverage(records, data):
    topic, kinds, facts = requirements_for(data)
    scoped = [row for row in records if row["subject"] == "self" and row["topic"].casefold() == topic]
    requirements = []
    for field, names in (("kind", kinds), ("fact_key", facts)):
        for name in names:
            matches = [row for row in scoped if row[field] == name]
            distinct = {}
            for row in matches:
                text = row["text"]
                distinct.setdefault(text, row)
            status = "available" if matches else "missing"
            if field == "fact_key" and len(distinct) > 1:
                status = "ambiguous"
            requirements.append({
                "field": field, "name": name, "status": status, "matches": len(matches),
                "evidence": list(distinct.values())[:3],
            })
    return {
        "complete": all(row["status"] == "available" for row in requirements),
        "requirements": requirements,
    }
