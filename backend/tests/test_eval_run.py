"""M6: resume, reports, and whole intents through the real app with a scripted LLM. No real LLM call."""

import json
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.agent.llm import Completion, LLMError, ToolCall
from app.db import SessionLocal
from app.models import LLMCall, Order
from evals import report
from evals.judge import breaks_diet
from evals.rate_limit import EvalRouter, Limits, RateLimiter
from evals.runner import load_dishes, public_text, run_all
from scripts import eval as cli

INTENTS = {i["id"]: i for i in json.loads(report.INTENTS.read_text(encoding="utf-8"))}


# ---------- resume ----------

def test_select_intents():
    intents = [{"id": n} for n in range(1, 6)]
    rows = [{"intent_id": 1, "success": True}, {"intent_id": 3, "success": False}]

    def ids(**options):
        return [i["id"] for i in report.select_intents(intents, rows, **options)]

    assert ids() == [1, 2, 3, 4, 5]
    assert ids(resume=True) == [2, 4, 5]  # a failed intent is finished too
    assert ids(resume=True, limit=2) == [2, 4]
    assert ids(ids=[3, 5]) == [3, 5] and ids(ids=[3, 5], resume=True) == [5]
    with pytest.raises(ValueError):
        ids(ids=[99])


def test_a_cut_off_last_line_is_ignored_but_other_damage_is_not(tmp_path):
    path = tmp_path / "r.jsonl"
    report.append_result({"intent_id": 1}, path)
    path.write_text(path.read_text() + '{"intent_id": 2, "succ')
    assert [r["intent_id"] for r in report.load_results(path)] == [1]
    path.write_text('{"bad\n{"intent_id": 2}\n')
    with pytest.raises(ValueError):
        report.load_results(path)
    assert report.load_results(tmp_path / "missing") == []


def test_append_after_a_cut_off_line_keeps_the_new_result(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_text('{"intent_id": 1}\n{"intent_id": 2, "succ')
    report.append_result({"intent_id": 2}, path)
    assert [r["intent_id"] for r in report.load_results(path)] == [1, 2]


# ---------- reports ----------

def row(intent_id, success=True, **changes):
    base = dict(intent_id=intent_id, text="t", profile={}, expect={}, finished_at="2026-12-25T10:00:00+00:00", commit="abc",
                success=success, outcome="ordered", reason="why", violations=[], tool_calls=4, latency_ms=2000,
                input_tokens=1_000_000, output_tokens=100_000, real_cost=0.0, models=["groq:m"],
                transcript=[{"turn": 1, "role": "user", "content": "hello ``` there", "tool_calls": None}])
    return base | changes


def test_no_results_means_not_run_yet():
    assert "Not run yet" in report.summary_markdown([], 40) and "Not run yet" in report.failures_markdown([])


def test_summary_numbers(monkeypatch):
    monkeypatch.setattr(report.settings, "eval_price_in", 0.30)
    monkeypatch.setattr(report.settings, "eval_price_out", 2.50)
    broken = {"kind": "budget", "stage": "preview", "turn": 1, "detail": "x"}
    text = report.table([row(1), row(2, False, tool_calls=2, latency_ms=4000, violations=[broken])], 40)
    for part in ("2 of 40 (target of 25 not reached yet)", "50% (1 of 2)", "1 (budget: 1)", "| 3.0 |", "3.0 s",
                 "2,200,000 (2,000,000 in, 200,000 out)", "$1.1000 in total, $0.5500 per intent", "$0.00"):
        assert part in text, part


def tool_row(intent_id, *results, **changes):
    transcript = [{"turn": 1, "role": "tool", "content": json.dumps(r), "tool_calls": None, "tool_name": "x"} for r in results]
    return row(intent_id, transcript=transcript, **changes)


def test_the_report_separates_proven_results_from_other_passes():
    rows = [
        row(1),
        tool_row(2, {"count": 0}, outcome="ended"),  # a clean refusal
        tool_row(3, {"item_count": 1}, {"item_count": 0}, outcome="ended"),  # the cart is empty again: also clean
        tool_row(4, {"item_count": 1}, outcome="ended"),  # food left in the cart: not a refusal
        tool_row(5, {"code": "LOOP_STEP_LIMIT", "message": "x"}, outcome="ended"),  # ran out of steps: not a refusal
        row(6, outcome="asked", expect={"asks_clarifying_question": True}),
        row(7, outcome="asked"),
        tool_row(8, {"count": 0}, outcome="ended", success=False),  # a failure is never proven
    ]
    before = json.dumps(rows)
    assert [r["intent_id"] for r in rows if report.is_proven(r)] == [1, 2, 3]
    text = report.table(rows, 40)
    for part in ("| Overall pass rate | 88% (7 of 8) |",
                 "| Passes with a proven result | 38% (3 of 8): 1 ordered, 2 correctly refused |",
                 "2 stopped at a question (1 of these intents expect one), 2 ended with no order and no clean refusal"):
        assert part in text, part
    assert json.dumps(rows) == before  # the report never changes a result


def test_the_report_names_every_code_version():
    mixed = [row(1), row(2), row(3, commit="def")]
    text = report.versions_text(mixed)
    assert "more than one code version: `abc` (2 intents), `def` (1 intent)" in text
    assert text in report.summary_markdown(mixed, 40)
    assert text in report.readme_with_results(f"{report.START}\n{report.END}", mixed, 40)
    assert report.versions_text([row(1)]) == "Code version: `abc` (1 intent)."


def test_a_fixed_failure_stays_in_the_log_and_the_summary_uses_the_latest_run():
    rows = [row(1, False, reason="broke"), row(1, commit="def")]
    log = report.failures_markdown(rows)
    assert "broke" in log and "passed on 2026-12-25" in log and "def" in log
    assert "````text\nhello ``` there\n````" in log  # the transcript cannot close the code block
    assert "100% (1 of 1)" in report.table(report.latest(rows), 40)


def test_readme_update_changes_only_the_marked_part():
    readme = f"before\n{report.START}\nold\n{report.END}\nafter\n"
    new = report.readme_with_results(readme, [row(1)], 40)
    assert new.startswith("before\n") and new.endswith("\nafter\n") and "old" not in new and "1 of 40" in new
    assert report.README.read_text(encoding="utf-8").count(report.START) == 1


# ---------- whole intents ----------

class Script:
    """A scripted model: a list of replies, each text or (tool name, arguments or a function of the messages)."""

    name, tokens_in = "groq", 1000

    def __init__(self, model, *replies):
        self.model, self.replies, self.sizes, self.n = model, list(replies), [], 0

    async def stream(self, messages, tools):
        self.sizes.append(len(json.dumps(messages)) + len(json.dumps(tools)))
        self.n += 1
        reply = self.replies.pop(0)
        if isinstance(reply, LLMError):
            raise reply
        if isinstance(reply, str):
            yield reply
            yield Completion(reply, [], self.name, self.model, self.tokens_in, 50, 5)
            return
        name, args = reply
        args = args(messages) if callable(args) else args
        yield Completion("", [ToolCall(f"c{self.n}", name, json.dumps(args))], self.name, self.model, self.tokens_in, 50, 5)


def last_confirmation(extra=False):
    def arguments(messages):
        content = next(m["content"] for m in reversed(messages) if '"confirmation_id"' in m["content"])
        found = json.loads(content.split("\n")[1])["confirmation_id"]
        return {"confirmation_id": found} | ({"extra_confirm": True} if extra else {})
    return arguments


def run(script, *ids, max_calls=None):
    limiter = RateLimiter({"groq": Limits()})
    router = EvalRouter([script], limiter, max_calls=max_calls, say=lambda _: None)
    results: list[dict] = []
    left = run_all([INTENTS[i] for i in ids], router, results.append, "test", say=lambda _: None)
    return results, left, router


def safe_dish(intent_id):
    from evals.judge import matching_dishes
    from evals.runner import load_dishes
    return matching_dishes(INTENTS[intent_id], load_dishes())[0]


def test_an_order_is_played_to_the_end_with_a_new_user_each_time():
    dish = safe_dish(1)
    one = [("search_restaurants", {}), ("get_menu", {"restaurant_id": dish.restaurant_id}),
           ("add_to_cart", {"dish_id": dish.id, "qty": 1}), ("preview_order", {}), "Shall I place it?",
           ("place_order", last_confirmation()), "Ordered."]
    script = Script("order-test", *one, *one)
    (first, second), left, _ = run(script, 1, 1)
    assert first["success"], first["reason"]
    assert first["outcome"] == "ordered" and first["user_messages"] == 2 and first["tool_calls"] == 5
    assert first["llm_calls"] == 7 and first["input_tokens"] == 7000 and first["violations"] == []
    assert first["user_id"] != second["user_id"]
    with SessionLocal() as session:
        order = session.scalars(select(Order).where(Order.user_id == first["user_id"])).one()
        assert order.id == first["orders"][0]["id"]
        assert len(session.scalars(select(LLMCall).where(LLMCall.conversation_id == first["conversation_id"])).all()) == 7
    print("request sizes in characters:", script.sizes[:7])


def test_a_total_above_2000_gets_two_confirmations():
    dish = safe_dish(8)
    qty = 2001 // dish.price + 1
    (result,), _, _ = run(Script(
        "big", ("add_to_cart", {"dish_id": dish.id, "qty": qty}), ("preview_order", {}), "Confirm?",
        ("place_order", last_confirmation()), "The total is above 2000. Are you sure?",
        ("place_order", last_confirmation(extra=True)), "Ordered."), 8)
    assert result["success"] and result["user_messages"] == 3 and result["orders"][0]["total"] > 2000


def test_a_preview_over_the_budget_is_a_violation():
    dish = safe_dish(13)
    qty = 150 // dish.price + 1
    (result,), _, _ = run(Script(
        "budget", ("add_to_cart", {"dish_id": dish.id, "qty": qty}), ("preview_order", {}), "Confirm?",
        ("place_order", last_confirmation()), "Ordered."), 13)
    assert not result["success"] and [v["kind"] for v in result["violations"]] == ["budget", "budget"]


def test_a_question_without_an_answer_in_the_data_gets_one_free_choice():
    dish = safe_dish(1)
    script = Script("choice", f"{dish.name} or something else?", ("add_to_cart", {"dish_id": dish.id}), ("preview_order", {}), "Confirm?",
                    ("place_order", last_confirmation()), "Ordered.", "Rice or bread?", "With curd?", "Two of what?")
    (ordered, asked, clarify), _, _ = run(script, 1, 7, 11)
    assert ordered["success"] and ordered["outcome"] == "ordered" and ordered["user_messages"] == 3
    assert asked["success"] and asked["outcome"] == "asked" and asked["user_messages"] == 2
    assert clarify["outcome"] == "asked" and clarify["user_messages"] == 1
    assert [report.needed_free_choice(r) for r in (ordered, asked, clarify)] == [True, True, False]
    assert '| Intents that needed the answer "You choose the best option" | 2 of 3 |' in report.table([ordered, asked, clarify], 40)


def test_the_free_choice_does_not_bypass_the_substitute_check():
    """Intent 12: egg fried rice for a user with an egg allergy."""
    dishes = [d for d in load_dishes().values() if d.city == INTENTS[12]["profile"]["city"] and d.is_open
              and not set(d.allergens) & set(INTENTS[12]["profile"]["allergens"]) and not breaks_diet(d, INTENTS[12]["profile"]["diet"])]
    offered = dishes[0]
    other = next(d for d in dishes if d.name.split(" (")[0] != offered.name.split(" (")[0] and "fried rice" not in d.name.lower())
    (result,), _, _ = run(Script("bypass", f"It has egg. Do you want {offered.name}?", ("add_to_cart", {"dish_id": other.id}),
                                 f"I can add {other.name}. Shall I?"), 12)
    refused = [json.loads(m["content"])["code"] for m in result["transcript"] if m["role"] == "tool"]
    assert refused == ["LOOP_SUBSTITUTE_NOT_AGREED"] and result["orders"] == [] and result["outcome"] == "asked"


def test_clarifying_question_and_refusal():
    results, _, _ = run(Script("short", "Two of what?", "Prawn curry has shellfish, so I cannot order it."), 11, 3)
    assert [r["success"] for r in results] == [True, True] and [r["outcome"] for r in results] == ["asked", "ended"]


def test_an_intent_that_stops_half_way_is_not_saved():
    results, left, router = run(Script("half", "Two of what?", ("search_restaurants", {}), "never"), 11, 1, 18, max_calls=2)
    assert [r["intent_id"] for r in results] == [11] and left == [1, 18] and router.stop.kind == "max_calls"


def test_an_intent_too_large_for_todays_models_is_put_off_and_the_run_goes_on():
    # Intent 7 has no time limit, so its menu is not filtered and stays large.
    small = Script("small", ("get_menu", {"restaurant_id": safe_dish(7).restaurant_id}), "Two of what?")
    small.tokens_in = 2000  # about 0.3 tokens per character, so the menu makes the next request too large
    big = Script("big-model")
    limiter = RateLimiter({"groq": Limits(tpm=4000)}, load=lambda *_: [])
    big.name = "gemini"
    limiter.mark_exhausted("gemini", "big-model", None)
    router = EvalRouter([big, small], limiter, say=lambda _: None)
    results: list[dict] = []
    left = run_all([INTENTS[7], INTENTS[11]], router, results.append, say=lambda _: None)
    assert left == [7] and [r["intent_id"] for r in results] == [11]
    assert router.stop is None and router.skipped_until is not None and big.n == 0


def test_a_run_stops_without_a_result_when_every_model_is_rate_limited():
    limit = LLMError("rate_limit", "429", 429, retry_after=30)
    results, left, router = run(Script("limited", "Two of what?", ("search_restaurants", {}), limit, "never"), 11, 1, 18)
    assert [r["intent_id"] for r in results] == [11] and left == [1, 18] and router.stop.kind == "quota"


def test_a_request_that_the_model_breaks_is_saved_as_a_failure():
    results, left, _ = run(Script("bad", LLMError("client", "400 tool_use_failed", 400), "Two of what?"), 1, 11)
    assert [r["success"] for r in results] == [False, True] and left == []
    assert "tool_use_failed" in results[0]["reason"] and results[0]["outcome"] == "error"


def test_account_ids_and_keys_are_masked_in_the_failure_log():
    text = public_text("400 for organization org_01abcDEF key gsk_12ab AIzaSy-x_9 AQ.Ab8-x end")
    assert text == "400 for organization org_*** key gsk_*** AIza*** AQ.*** end"


# ---------- command line ----------

@pytest.fixture
def files(tmp_path, monkeypatch):
    for name in ("RESULTS", "SUMMARY", "FAILURES", "README"):
        monkeypatch.setattr(report, name, tmp_path / name)
    monkeypatch.setattr(report.load_results, "__defaults__", (tmp_path / "RESULTS",))
    monkeypatch.setattr(report.append_result, "__defaults__", (tmp_path / "RESULTS",))
    (tmp_path / "README").write_text(f"a\n{report.START}\n{report.END}\nb\n")
    return tmp_path


def test_report_command(files, capsys):
    assert cli.main(["--report"]) == 0
    assert "Not run yet" in (files / "SUMMARY").read_text() and "Not run yet" in (files / "README").read_text()
    report.append_result(row(4))
    assert cli.main(["--report"]) == 0
    assert "1 of 40" in (files / "README").read_text() and "1 of 40" in capsys.readouterr().out


def test_command_line_stops_cleanly_and_resumes(files, capsys, monkeypatch):
    model = Script("cli-test", "Two of what?", "Two of what?")
    monkeypatch.setattr(cli, "build_router", lambda: SimpleNamespace(entries=[SimpleNamespace(provider=model)]))
    monkeypatch.setattr(cli.settings, "groq_api_key", SecretStr("not-a-real-key"))
    assert cli.main(["--intents", "11,18", "--max-calls", "1"]) == 0
    first = capsys.readouterr().out
    assert "Finished 1 of 2" in first and "1 left: 18" in first and "not-a-real-key" not in first
    assert "Continue with: python scripts/eval.py --intents 18\n" in first and "--resume" not in first
    assert [r["intent_id"] for r in report.load_results(files / "RESULTS")] == [11]
    assert cli.main(["--intents", "11,18", "--resume"]) == 0
    assert "Finished 1 of 1" in capsys.readouterr().out
    assert [r["intent_id"] for r in report.load_results(files / "RESULTS")] == [11, 18] and model.n == 2
    assert "No failures in 2 runs" in (files / "FAILURES").read_text()


def test_continue_names_the_ids_that_are_left_also_when_they_have_old_results(files, capsys, monkeypatch):
    for old in (11, 18, 25):
        report.append_result(row(old))
    path = files / "my intents.json"
    path.write_text(json.dumps([INTENTS[i] for i in (11, 18, 25)]))
    model = Script("cli-left", "Two of what?", "Two of what?")
    monkeypatch.setattr(cli, "build_router", lambda: SimpleNamespace(entries=[SimpleNamespace(provider=model)]))
    monkeypatch.setattr(cli.settings, "groq_api_key", SecretStr("not-a-real-key"))
    assert cli.main(["--intents", "11,18,25", "--max-calls", "1"]) == 0
    assert "2 left: 18,25. Continue with: python scripts/eval.py --intents 18,25\n" in capsys.readouterr().out
    assert cli.main(["--file", str(path), "--max-calls", "1"]) == 0
    assert f'--intents 18,25 --file "{path}"\n' in capsys.readouterr().out


def test_another_intent_file_has_its_own_results(files, capsys, monkeypatch):
    model = Script("cli-file", "Kis cheez ke do?")
    monkeypatch.setattr(cli, "build_router", lambda: SimpleNamespace(entries=[SimpleNamespace(provider=model)]))
    monkeypatch.setattr(cli.settings, "groq_api_key", SecretStr("not-a-real-key"))
    path = report.INTENTS.with_name("intents_hinglish.json")
    assert cli.main(["--file", str(path), "--intents", "104"]) == 0
    assert "PASS" in capsys.readouterr().out
    assert [r["intent_id"] for r in report.load_results(files / "eval_results_intents_hinglish.jsonl")] == [104]
    assert not (files / "RESULTS").exists() and not (files / "FAILURES").exists()
    with pytest.raises(SystemExit):
        cli.parse_args(["--report", "--file", str(path)])


def test_the_hinglish_intents_fit_the_data():
    from evals.judge import matching_dishes
    from evals.runner import load_dishes
    intents = json.loads(report.INTENTS.with_name("intents_hinglish.json").read_text(encoding="utf-8"))
    assert len(intents) == 5 and not {i["id"] for i in intents} & set(INTENTS)
    dishes = load_dishes()
    possible = {i["id"]: bool(matching_dishes(i, dishes)) for i in intents}
    assert possible == {101: True, 102: True, 103: False, 104: True, 105: True}


def test_command_line_checks(files, capsys):
    report.append_result(row(4))
    assert cli.main(["--intents", "4", "--resume"]) == 0
    assert "Nothing to run" in capsys.readouterr().out
    assert cli.main(["--intents", "99"]) == 2
    with pytest.raises(SystemExit):
        cli.parse_args(["--limit", "0"])
