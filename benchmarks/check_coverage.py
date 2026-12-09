"""Exercise explicit evidence checks on a subset of the previous held-out cases."""
import json
from pathlib import Path

from personal_memory.coverage import coverage


# The calling application requests labels; this benchmark supplies synthetic labels.
# Nothing in the coverage function reads the cases' expected answers.
CHECKS = {
    "t1": ([], ["housing.electricity_paid_until"], {"b": "housing.electricity_paid_until"}),
    "t2": ([], ["housing.electricity_paid_until"],
           {"a": "housing.electricity_paid_until", "b": "housing.electricity_paid_until"}),
    "t3": (["skill", "goal"], [], {"a": "skill", "b": "goal", "c": "goal"}),
    "t4": (["goal", "time"], [], {"a": "goal", "b": "time", "c": "time", "e": "time"}),
    "t7": ([], ["metro.pass_expiry"], {"c": "metro.pass_expiry"}),
    "t8": ([], ["budget.previous_rejection", "budget.tax_confirmation"],
           {"a": "budget.previous_rejection", "b": "budget.tax_confirmation"}),
    "t10": ([], ["project.release_method"],
            {"a": "project.release_method", "b": "project.release_method", "c": "project.release_method"}),
    "t11": ([], ["guest.sesame_allergy"], {"c": "guest.sesame_allergy"}),
}


def main():
    cases = json.loads(Path(__file__).with_name("recall_cases.json").read_text(encoding="utf-8"))
    count = 0
    for case in cases:
        if case["id"] not in CHECKS:
            continue
        kinds, facts, supplied_labels = CHECKS[case["id"]]
        scope = case.get("known_scope", {})
        rows = []
        for key, text in case["memories"]:
            if scope.get(key) == "expired":
                continue
            label = supplied_labels.get(key, "experience")
            rows.append({
                "id": key, "topic": case["topic"], "text": text,
                "kind": "experience" if "." in label else label,
                "fact_key": label if "." in label else None,
                "subject": scope.get(key, "self"),
            })
        request = {"topic": case["topic"], "required_kinds": kinds, "required_facts": facts}
        result = coverage(rows, request)
        ids = {row["id"] for item in result["requirements"] for row in item["evidence"]}
        expected = set(case["expected"])
        count += ids == expected and result["complete"] == bool(expected)
        states = ", ".join(item["name"] + "=" + item["status"] for item in result["requirements"])
        print(case["id"], states, "evidence:", sorted(ids))
        if case["id"] == "t8":
            broad = coverage(rows, {"topic": case["topic"], "required_kinds": ["experience"],
                                    "required_facts": ["budget.tax_confirmation"]})
            broad_ids = {row["id"] for item in broad["requirements"] for row in item["evidence"]}
            print("  使用泛化经历类别时，额外返回:", sorted(broad_ids - expected))
    print(f"正确报告 {count}/{len(CHECKS)}。本轮标签由测试构造，未评价自动打标。")
    if count != len(CHECKS):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
