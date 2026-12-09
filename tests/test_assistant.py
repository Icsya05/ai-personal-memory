from datetime import date
import unittest

from personal_memory.assistant import MemoryAssistant


class ScriptedModel:
    def __init__(self, *outputs):
        self.outputs = iter(outputs)
        self.calls = []

    def complete(self, instructions, payload, schema=None):
        self.calls.append((instructions, payload))
        return next(self.outputs)


class Memory:
    def __init__(self):
        self.requests = []
        self.covered = {}
        self.notes = []

    def request(self, method, path, body=None):
        self.requests.append((method, path, body))
        if path == "/memories":
            self.notes.append(body)
            return {"id": "saved"}
        if path == "/coverage":
            return self.covered
        if path == "/search":
            return {"evidence": []}
        raise AssertionError(path)


class AssistantTests(unittest.TestCase):
    def test_capture_only_verbatim_and_reject_unknown_fact_label(self):
        model = ScriptedModel({"observations": [
            {"quote": "我这周周四能练半小时。", "kind": "time", "subject": "self", "fact_key": None},
            {"quote": "室友有两小时。", "kind": "time", "subject": "other", "fact_key": None},
            {"quote": "我周五也有一小时。", "kind": "time", "subject": "self", "fact_key": None},
            {"quote": "我这周周四能练半小时。", "kind": "time", "subject": "self", "fact_key": "unapproved.key"},
        ]})
        memory = Memory()
        app = MemoryAssistant(memory, model, "算法练习", readers=["tutor"])
        result = app.remember("室友有两小时。我这周周四能练半小时。", "source-1", date(2026, 12, 9))
        self.assertEqual(len(result), 1)
        self.assertEqual(memory.notes[0]["subject"], "self")
        self.assertEqual(memory.notes[0]["text"], "我这周周四能练半小时。")
        self.assertEqual(memory.notes[0]["readers"], ["tutor"])

    def test_missing_exact_fact_yields_no_guess(self):
        model = ScriptedModel({"task": "general", "required_kinds": [],
                               "required_facts": ["bill.paid_until"], "recall_query": ""})
        memory = Memory()
        memory.covered = {"complete": False, "requirements": [
            {"name": "bill.paid_until", "status": "missing", "evidence": []}]}
        app = MemoryAssistant(memory, model, "自住房", {"bill.paid_until": "电费缴到的日期"})
        result = app.ask("电费交到哪天了？")
        self.assertIn("电费缴到的日期", result["answer"])
        self.assertFalse(result["sources"])
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(memory.requests[0][1], "/coverage")
        self.assertEqual(len(memory.requests), 1)

    def test_plan_answer_gets_only_approved_evidence_and_reports_missing(self):
        model = ScriptedModel(
            {"task": "plan", "required_kinds": ["goal", "time"], "required_facts": [], "recall_query": ""},
            {"answer": "没找到可用时段。你下周哪天有空？", "citations": ["real", "invented"]},
        )
        memory = Memory()
        memory.covered = {"complete": False, "requirements": [
            {"name": "goal", "status": "available", "evidence": [
                {"id": "real", "text": "我希望能给同事讲清版本回滚。", "kind": "goal", "subject": "self", "fact_key": None}]},
            {"name": "time", "status": "missing", "evidence": []},
        ]}
        app = MemoryAssistant(memory, model, "演练")
        result = app.ask("排一下下周练习")
        self.assertIn("哪天有空", result["answer"])
        self.assertEqual([row["id"] for row in result["sources"]], ["real"])
        self.assertEqual(model.calls[1][1]["missing"], ["time"])

    def test_relative_week_limits_end_on_the_intended_week(self):
        model = ScriptedModel({"observations": [
            {"quote": "下周我只有周二和周四有空。", "kind": "time", "subject": "self", "fact_key": None},
            {"quote": "平时我更习惯晚饭后练习。", "kind": "preference", "subject": "self", "fact_key": None},
        ]})
        memory = Memory()
        app = MemoryAssistant(memory, model, "值班练习")
        app.remember("下周我只有周二和周四有空。平时我更习惯晚饭后练习。",
                     "source-2", date(2026, 12, 9))
        self.assertEqual(memory.notes[0]["valid_until"], "2026-12-20")
        self.assertNotIn("valid_until", memory.notes[1])

    def test_analogy_can_be_recalled_alongside_checked_learning_evidence(self):
        model = ScriptedModel(
            {"task": "explain", "use_memory": True, "required_kinds": ["skill"],
             "required_facts": [], "recall_query": "逐个处理并直接更新结果"},
            {"answer": "先看刚才那一步。", "citations": []},
        )
        memory = Memory()
        memory.covered = {"complete": False, "requirements": [
            {"name": "skill", "status": "missing", "evidence": []}]}
        app = MemoryAssistant(memory, model, "学习", strategy="hybrid")
        app.ask("这个场景和我之前的哪个办法相通？")
        self.assertEqual([call[1] for call in memory.requests],
                         ["/coverage", "/search", "/search"])
        self.assertEqual(memory.requests[-1][2]["query"], "逐个处理并直接更新结果")

    def test_exact_date_uses_verbatim_evidence_without_guessing_year(self):
        model = ScriptedModel({"task": "general", "required_kinds": ["time"],
                               "required_facts": ["bill.paid_until"], "recall_query": ""})
        memory = Memory()
        memory.covered = {"complete": True, "requirements": [
            {"name": "bill.paid_until", "status": "available", "evidence": [
                {"id": "date", "text": "我家电费预缴到六月三十日。", "occurred_on": "2026-12-09"}]}]}
        app = MemoryAssistant(memory, model, "自住房", {"bill.paid_until": "缴费日期"})
        result = app.ask("交到什么时候？")
        self.assertIn("我家电费预缴到六月三十日。", result["answer"])
        self.assertNotIn("2026年6月30日", result["answer"])
        self.assertEqual(result["sources"][0]["id"], "date")
        self.assertEqual(len(model.calls), 1)

    def test_uncertain_or_ungrounded_value_is_not_saved_as_fact(self):
        model = ScriptedModel({"observations": [
            {"quote": "我不清楚电费交到了几号。", "subject": "self", "kind": "decision",
             "fact_key": "bill.paid_until", "value_quote": "几号"},
            {"quote": "上周我问过缴费日期。", "subject": "self", "kind": "experience",
             "fact_key": "bill.paid_until", "value_quote": "六月十日"},
            {"quote": "电费交到了七月二日。", "subject": "self", "kind": "decision",
             "fact_key": "bill.paid_until", "value_quote": "七月二日"},
        ]})
        memory = Memory()
        app = MemoryAssistant(memory, model, "自住房", {"bill.paid_until": "缴费日期"})
        app.remember("我不清楚电费交到了几号。上周我问过缴费日期。电费交到了七月二日。",
                     "turn", date(2026, 12, 9))
        tagged = [row["text"] for row in memory.notes if row.get("fact_key")]
        self.assertEqual(tagged, ["电费交到了七月二日。"])

    def test_sentence_id_preserves_original_words_and_punctuation(self):
        model = ScriptedModel({"observations": [
            {"sentence": 2, "quote": "周四十五分", "subject": "self", "kind": "time", "fact_key": None},
            {"sentence": 12, "subject": "self", "kind": "time", "fact_key": None},
        ]})
        memory = Memory()
        app = MemoryAssistant(memory, model, "演练")
        app.remember("练交接。下周我只有周二和周四各十五分钟，周六有四十五分钟。",
                     "turn", date(2026, 12, 9))
        self.assertEqual([row["text"] for row in memory.notes],
                         ["下周我只有周二和周四各十五分钟，周六有四十五分钟。"])
