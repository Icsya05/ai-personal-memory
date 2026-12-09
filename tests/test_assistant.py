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
            {"task": "plan", "required_kinds": ["goal", "constraint"], "required_facts": [], "recall_query": ""},
            {"answer": "先写回滚步骤，再模拟一次交接。", "citations": ["real", "invented"]},
        )
        memory = Memory()
        memory.covered = {"complete": False, "requirements": [
            {"name": "goal", "status": "available", "evidence": [
                {"id": "real", "text": "我希望能给同事讲清版本回滚。", "kind": "goal", "subject": "self", "fact_key": None}]},
            {"name": "constraint", "status": "missing", "evidence": []},
        ]}
        app = MemoryAssistant(memory, model, "演练")
        result = app.ask("排一下下周练习")
        self.assertEqual(result["answer"], "先写回滚步骤，再模拟一次交接。")
        self.assertEqual([row["id"] for row in result["sources"]], ["real"])
        self.assertEqual(model.calls[1][1]["missing"], ["constraint"])
        self.assertEqual(model.calls[1][1]["schedule"], "只给步骤")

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

    def test_chat_uses_recent_turns_and_saves_only_when_enabled(self):
        from unittest.mock import patch
        from personal_memory.assistant import chat

        class DemoApp:
            def __init__(self):
                self.saved = []
                self.questions = []

            def remember(self, message, turn, occurred_on):
                self.saved.append(message)
                return []

            def ask(self, question, recent):
                self.questions.append((question, recent))
                return {"answer": "模型回答", "sources": []}

        for enabled in (False, True):
            app = DemoApp()
            with patch("builtins.input", side_effect=["我周四有空", "那这天怎么练？", "/quit"]), patch("builtins.print"):
                chat(app, enabled)
            self.assertEqual(app.saved, ["我周四有空", "那这天怎么练？"] if enabled else [])
            self.assertEqual(app.questions[1][1], [{"user": "我周四有空", "assistant": "模型回答"}])

    def test_analogy_requires_verbatim_method_and_result_before_answering(self):
        model = ScriptedModel(
            {"task": "general", "use_memory": True, "required_kinds": [],
             "required_facts": [], "recall_query": "怎样追踪最后一位经手人"},
            {"matches": [
                {"id": "first", "method_quote": "双方签字", "result_quote": "查到了最后经手人"},
                {"id": "second", "method_quote": "只记总数", "result_quote": "消除了重复统计"},
            ]},
            {"answer": "借出时双方签字。", "citations": ["first", "second"]},
        )

        class Candidates(Memory):
            def request(self, method, path, body=None):
                return {"evidence": [
                    {"id": "first", "text": "每次交接都双方签字，后来查到了最后经手人"},
                    {"id": "second", "text": "上次只记总数，另外打印了标签"},
                ]}

        app = MemoryAssistant(Candidates(), model, "新活动", strategy="hybrid")
        result = app.ask("有没有交接方面的旧经验？")
        self.assertEqual([row["id"] for row in result["sources"]], ["first"])
        self.assertEqual([row["id"] for row in model.calls[-1][1]["evidence"]], ["first"])

    def test_schedule_labels_can_share_one_verbatim_sentence(self):
        model = ScriptedModel({"observations": [
            {"sentence": 1, "kinds": ["time", "constraint"], "subject": "self", "fact_key": None},
        ]})
        memory = Memory()
        app = MemoryAssistant(memory, model, "演练")
        message = "我周四能练半小时，但只能用手机。"
        app.remember(message, "turn", date(2026, 12, 9))
        self.assertEqual({row["kind"] for row in memory.notes}, {"time", "constraint"})
        self.assertTrue(all(row["text"] == message for row in memory.notes))

    def test_unknown_fact_label_does_not_discard_valid_time_and_constraint(self):
        model = ScriptedModel({"observations": [
            {"sentence": 1, "kinds": ["constraint", "time"], "subject": "self",
             "fact_key": "only phone available", "value_quote": "only phone available"},
        ]})
        memory = Memory()
        source = "下周我周三只有手机能用，空出二十分钟，周五可以上机半小时。"
        MemoryAssistant(memory, model, "会议排练").remember(source, "turn", date(2026, 12, 9))
        self.assertEqual({row["kind"] for row in memory.notes}, {"time", "constraint"})
        for row in memory.notes:
            self.assertEqual(row["text"], source)
            self.assertEqual(row["valid_until"], "2026-12-20")
            self.assertNotIn("fact_key", row)

    def test_schedule_does_not_add_unverified_calendar_dates(self):
        model = ScriptedModel(
            {"task": "plan", "required_kinds": ["time"], "required_facts": []},
            {"answer": "周三下午（2026-12-13）用手机练十五分钟。周五晚上再复盘。", "citations": ["time"]},
        )
        memory = Memory()
        memory.covered = {"complete": True, "requirements": [
            {"name": "time", "status": "available", "evidence": [
                {"id": "time", "text": "下周周三有二十分钟，只能用手机。周五晚上也有空。"}]}]}
        app = MemoryAssistant(memory, model, "演练")
        self.assertEqual(app.ask("下周帮我排一下")["answer"], "周三用手机练十五分钟。周五晚上再复盘。")

    def test_plan_requests_missing_availability_before_picking_days(self):
        model = ScriptedModel({"task": "plan", "required_kinds": ["goal"],
                               "required_facts": [], "recall_query": ""})
        memory = Memory()
        memory.covered = {"complete": False, "requirements": [
            {"name": "goal", "status": "available", "evidence": [
                {"id": "goal", "text": "我想练会交接。", "kind": "goal"}]},
            {"name": "time", "status": "missing", "evidence": []},
        ]}
        result = MemoryAssistant(memory, model, "交接").ask("按我的空闲时间安排下周练习")
        self.assertIn("哪天", result["answer"])
        self.assertIn("我想练会交接。", result["answer"])
        self.assertEqual(len(model.calls), 1)
        self.assertIn("time", memory.requests[0][2]["required_kinds"])

    def test_flexible_plan_proceeds_with_goal_when_time_is_missing(self):
        model = ScriptedModel(
            {"task": "plan", "required_kinds": ["goal", "time"]},
            {"answer": "先分装易坏的食材，再用两顿饭消耗冷藏剩菜。\n每周日复盘。\n你哪天有空？",
             "citations": ["goal"]},
        )
        memory = Memory()
        memory.covered = {"complete": False, "requirements": [
            {"name": "goal", "status": "available", "evidence": [
                {"id": "goal", "text": "想先吃完冷藏剩菜。", "kind": "goal"}]},
            {"name": "time", "status": "missing", "evidence": []},
        ]}
        result = MemoryAssistant(memory, model, "家庭备餐").ask("安排一下下周的备餐，给我几件有空时能做的事。")
        self.assertEqual(result["answer"], "先分装易坏的食材，再用两顿饭消耗冷藏剩菜。")
        self.assertEqual(model.calls[-1][1]["schedule"], "只给步骤")
        self.assertEqual([row["id"] for row in result["sources"]], ["goal"])

    def test_continue_from_user_availability_already_given_in_chat(self):
        model = ScriptedModel(
            {"task": "plan", "required_kinds": ["time"]},
            {"answer": "周四先练两段开头。", "citations": []},
        )
        memory = Memory()
        memory.covered = {"complete": False, "requirements": [
            {"name": "time", "status": "missing", "evidence": []},
        ]}
        recent = [{"user": "下周周四有半小时。", "assistant": "好。"}]
        result = MemoryAssistant(memory, model, "播客排练").ask("按我下周的空闲时间排练", recent)
        self.assertEqual(result["answer"], "周四先练两段开头。")
        self.assertEqual(model.calls[-1][1]["schedule"], "按已有时段安排")

    def test_schedule_keeps_known_times_when_other_evidence_fills_context(self):
        model = ScriptedModel(
            {"task": "plan", "required_kinds": ["goal", "skill", "constraint"]},
            {"answer": "周四先试录一段。", "citations": ["time"]},
        )
        memory = Memory()
        memory.covered = {"complete": True, "requirements": [
            {"name": kind, "status": "available", "evidence": [
                {"id": f"{kind}-{i}", "text": "播客排练记录", "kind": kind} for i in range(3)]}
            for kind in ("goal", "skill", "constraint")
        ] + [{"name": "time", "status": "available", "evidence": [
            {"id": "time", "text": "下周周四有半小时。", "kind": "time"}]}]}
        result = MemoryAssistant(memory, model, "播客排练").ask("按我下周的空闲时间排练")
        self.assertEqual([row["id"] for row in result["sources"]], ["time"])

    def test_chat_writes_quietly_and_shows_sources_only_on_request(self):
        from unittest.mock import Mock, patch
        from personal_memory.assistant import chat

        app = Mock()
        app.remember.return_value = [{"id": "saved"}]
        app.ask.return_value = {"answer": "先写一段开场。", "sources": [{"id": "s1", "text": "旧开场。"}]}
        with patch("builtins.input", side_effect=["继续练", "/sources", "/quit"]), patch("builtins.print") as output:
            chat(app, True)
        messages = [args[0] for args, _ in output.call_args_list]
        self.assertTrue(any("/sources" in message for message in messages[:-2]))
        self.assertEqual(messages[-2:], ["先写一段开场。", "依据 s1：旧开场。"])
        self.assertFalse(any("已写入" in message for message in messages))
        self.assertEqual(app.remember.call_count, 1)
        self.assertEqual(app.ask.call_count, 1)

    def test_saving_failure_does_not_interrupt_chat_or_repeat_notice(self):
        from unittest.mock import Mock, patch
        from urllib.error import HTTPError
        from personal_memory.assistant import chat

        app = Mock()
        app.remember.side_effect = [HTTPError("http://localhost", 400, "bad observation", {}, None),
                                    OSError("memory unavailable"), []]
        app.ask.return_value = {"answer": "先做一遍。", "sources": []}
        with patch("builtins.input", side_effect=["第一次", "再来一次", "然后呢", "/quit"]), patch("builtins.print") as output:
            chat(app, True)
        messages = [args[0] for args, _ in output.call_args_list]
        self.assertEqual(sum("保存中断" in message for message in messages), 1)
        self.assertEqual(messages.count("先做一遍。"), 3)

    def test_explicit_third_party_sentence_is_not_promoted_by_model(self):
        model = ScriptedModel({"observations": [
            {"sentence": 1, "subject": "self", "kinds": ["constraint"],
             "fact_key": "bill.paid_until", "value_quote": "七月二日"},
        ]})
        memory = Memory()
        app = MemoryAssistant(memory, model, "租住屋", {"bill.paid_until": "缴费日期"})
        self.assertFalse(app.remember("同事家的电费交到了七月二日。", "turn", date(2026, 12, 9)))
        self.assertFalse(memory.notes)

    def test_learning_example_with_timestamp_is_not_treated_as_a_calendar_plan(self):
        model = ScriptedModel(
            {"task": "plan", "required_kinds": ["skill", "goal", "time"], "required_facts": []},
            {"answer": "在样例 2026-12-09 08:55 [ERROR] 中找出时间戳。", "citations": []},
        )
        memory = Memory()
        memory.covered = {"complete": False, "requirements": [
            {"name": "goal", "status": "missing", "evidence": []}]}
        answer = MemoryAssistant(memory, model, "排错").ask("给我一个看日志的练习")
        self.assertIn("08:55", answer["answer"])
        self.assertEqual(memory.requests[0][2]["required_kinds"], ["skill", "goal"])

    def test_question_about_a_day_is_not_an_availability_statement(self):
        from personal_memory.assistant import has_schedule_in_current_turns

        self.assertFalse(has_schedule_in_current_turns("我周四是不是有两小时空？", []))
        self.assertFalse(has_schedule_in_current_turns("如果周四有两小时，该怎么练", []))
        self.assertTrue(has_schedule_in_current_turns("周四有一个小时。我该怎么练？", []))

    def test_assistant_can_share_topic_id_while_using_its_own_display_name(self):
        model = ScriptedModel(
            {"observations": [{"sentence": 1, "kinds": ["goal"], "subject": "self", "fact_key": None}]},
            {"task": "general", "required_facts": ["meeting.duration"], "required_kinds": []},
        )
        memory = Memory()
        memory.covered = {"complete": False, "requirements": [
            {"name": "meeting.duration", "status": "missing", "evidence": []}]}
        app = MemoryAssistant(memory, model, "路演练习", {"meeting.duration": "汇报时长"},
                              topic_id="stable-id")
        app.remember("我想把介绍练得更短。", "source", date(2026, 12, 9))
        app.ask("之前说控制到多久？")
        self.assertEqual(memory.notes[0]["topic_id"], "stable-id")
        self.assertNotIn("topic", memory.notes[0])
        self.assertEqual(memory.requests[1][2]["topic_id"], "stable-id")
        self.assertEqual(model.calls[1][1]["topic"], "路演练习")
