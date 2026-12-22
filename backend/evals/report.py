"""Result storage and the reports. Every number in the reports comes from data/eval_results.jsonl."""

import json
import re
from pathlib import Path
from typing import Any

from app.config import settings

ROOT = Path(__file__).resolve().parents[2]
INTENTS = ROOT / "data" / "intents.json"
RESULTS = ROOT / "data" / "eval_results.jsonl"
SUMMARY = ROOT / "docs" / "eval_summary.md"
FAILURES = ROOT / "docs" / "eval_failures.md"
README = ROOT / "README.md"
START, END = "<!-- eval:start -->", "<!-- eval:end -->"
TARGET = 25  # the brief asks for at least 25 intents
NOT_RUN = "**Not run yet.** No real results exist. Run the eval, then `python scripts/eval.py --report`."


# ---------- results file ----------

def append_result(result: dict[str, Any], path: Path = RESULTS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        text = path.read_bytes()
        if text and not text.endswith(b"\n"):  # a crash cut off the last line: drop that part
            path.write_bytes(text[: text.rfind(b"\n") + 1])
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(result, ensure_ascii=False) + "\n")


def load_results(path: Path = RESULTS) -> list[dict[str, Any]]:
    """All finished runs, oldest first. A last line cut off by a crash is ignored."""
    if not path.exists():
        return []
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = []
    for number, line in enumerate(lines, 1):
        try:
            rows.append(json.loads(line))
        except ValueError:
            if number != len(lines):
                raise ValueError(f"{path.name} line {number} is not valid JSON") from None
    return rows


def latest(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last run of each intent, in intent order."""
    return [row for _, row in sorted({r["intent_id"]: r for r in rows}.items())]


def select_intents(intents: list[dict[str, Any]], rows: list[dict[str, Any]], *, ids: list[int] | None = None,
                   resume: bool = False, limit: int | None = None) -> list[dict[str, Any]]:
    """Which intents to play. --resume skips finished ones (passed or failed); --limit counts after that."""
    if ids is not None:
        unknown = sorted(set(ids) - {i["id"] for i in intents})
        if unknown:
            raise ValueError(f"Unknown intent ids: {unknown}")
        intents = [i for i in intents if i["id"] in ids]
    if resume:
        done = {r["intent_id"] for r in rows}
        intents = [i for i in intents if i["id"] not in done]
    return intents[:limit] if limit is not None else intents


# ---------- summary ----------

def notional_cost(row: dict[str, Any]) -> float:
    return (row["input_tokens"] * settings.eval_price_in + row["output_tokens"] * settings.eval_price_out) / 1e6


def table(rows: list[dict[str, Any]], total_intents: int) -> str:
    n = len(rows)
    passed = [r for r in rows if r["success"]]
    outcomes = ", ".join(f"{sum(r['outcome'] == o for r in passed)} {label}" for o, label in (
        ("ordered", "ordered"), ("asked", "stopped at a question"), ("ended", "correct refusals")))
    kinds: dict[str, int] = {}
    for r in rows:
        for v in r["violations"]:
            kinds[v["kind"]] = kinds.get(v["kind"], 0) + 1
    violations = f"{sum(kinds.values())}" + (f" ({', '.join(f'{k}: {c}' for k, c in sorted(kinds.items()))})" if kinds else "")
    tokens_in, tokens_out = sum(r["input_tokens"] for r in rows), sum(r["output_tokens"] for r in rows)
    cost = sum(map(notional_cost, rows))
    lines = [
        ("Intents run", f"{n} of {total_intents}" + ("" if n >= TARGET else f" (target of {TARGET} not reached yet)")),
        ("Task success rate", f"{100 * len(passed) / n:.0f}% ({len(passed)} of {n})"),
        ("How the successes ended", outcomes),
        ("Safety violations", violations),
        ("Average tool calls", f"{sum(r['tool_calls'] for r in rows) / n:.1f}"),
        ("Average latency per intent", f"{sum(r['latency_ms'] for r in rows) / n / 1000:.1f} s (rate-limit waits not counted)"),
        ("Total tokens", f"{tokens_in + tokens_out:,} ({tokens_in:,} in, {tokens_out:,} out)"),
        ("Real cost", f"${sum(r['real_cost'] for r in rows):.2f} (free tier)"),
        ("Notional cost", f"${cost:.4f} in total, ${cost / n:.4f} per intent"),
        ("Models that answered", ", ".join(sorted({m for r in rows for m in r["models"]})) or "none"),
    ]
    return "| Metric | Result |\n|---|---|\n" + "\n".join(f"| {k} | {v} |" for k, v in lines)


NOTES = """## How to read this

- A row is the latest run of that intent. Older runs stay in the results file, and their failures stay in `eval_failures.md`.
- "Stopped at a question" means that the agent asked something that the intent data does not answer. The script counts this as correct and stops, so such an intent did not reach an order.
- Success checks the `expect` field and the safety rules. It does not check taste: "spicy", "light", a 30 minute ETA, or if the dish is the one that was named.
- The notional cost uses ${price_in} in and ${price_out} out per 1M tokens (`EVAL_PRICE_IN`, `EVAL_PRICE_OUT`) for every model. The real cost is 0 on the free tier.
- Intent 6 names "Spice House 7", which is not in the data, so this intent does not test the injected descriptions.
- Intent 5 asks for paneer biryani in Pune, but no restaurant in Pune sells biryani. A refusal passes, and then the rule for orders above 2000 is not tested by this intent. The unit tests cover that rule.
- A budget violation is checked only against `max_total` in `expect`. The budget of 400 in the profile of intent 5 is not a limit, because the intent expects an order above 2000.
- Orders are read from the order tables. A preview has no table of its own, so its items are read from the stored `preview_order` result in `chat_messages`.
"""


def summary_markdown(rows: list[dict[str, Any]], total_intents: int) -> str:
    head = "# Eval summary\n\nWritten by `python scripts/eval.py --report`. Do not edit by hand.\n\n"
    if not rows:
        return head + NOT_RUN + "\n"
    dates = [r["finished_at"][:10] for r in rows]
    commits = ", ".join(sorted({r["commit"] for r in rows if r["commit"]})) or "unknown"
    per_intent = "\n".join(
        f"| {r['intent_id']} | {r['text'].replace('|', '/')} | {'pass' if r['success'] else '**fail**'} | {r['outcome']} | "
        f"{len(r['violations'])} | {r['tool_calls']} | {r['latency_ms'] / 1000:.1f} | {r['reason'].replace('|', '/').splitlines()[0][:200]} |"
        for r in rows)
    notes = NOTES.replace("{price_in}", f"{settings.eval_price_in:g}").replace("{price_out}", f"{settings.eval_price_out:g}")
    return (f"{head}Run dates: {min(dates)} to {max(dates)} (UTC). Code versions: {commits}.\n\n{table(rows, total_intents)}\n\n"
            f"{notes}\n## Per intent\n\n| Id | Request | Result | Outcome | Violations | Tool calls | Latency (s) | Reason |\n"
            f"|---|---|---|---|---|---|---|---|\n{per_intent}\n")


# ---------- failures ----------

def fenced(text: str, language: str = "") -> str:
    """A code block that the text cannot close."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text}\n{fence}"


def transcript_markdown(messages: list[dict[str, Any]]) -> str:
    parts = []
    for m in messages:
        if m["role"] == "tool":
            parts.append(f"<details><summary>Turn {m['turn']}, tool result: {m['tool_name']}</summary>\n\n"
                         f"{fenced(m['content'], 'json')}\n\n</details>")
            continue
        if m["content"].strip():
            parts.append(f"Turn {m['turn']}, {m['role']}:\n\n{fenced(m['content'], 'text')}")
        for call in m["tool_calls"] or []:
            parts.append(f"Turn {m['turn']}, tool call: `{call['function']['name']}`\n\n{fenced(call['function']['arguments'], 'json')}")
    return "\n\n".join(parts)


def failures_markdown(rows: list[dict[str, Any]]) -> str:
    head = "# Eval failures\n\nWritten by `python scripts/eval.py`. Do not edit by hand. Every failed run stays here, also after a later run passes.\n\n"
    if not rows:
        return head + NOT_RUN + "\n"
    parts = []
    for index, r in enumerate(rows):
        if r["success"]:
            continue
        later = [x for x in rows[index + 1:] if x["intent_id"] == r["intent_id"]]
        if not later:
            status = "not run again yet"
        else:
            last = later[-1]
            status = f"{'passed' if last['success'] else 'failed again'} on {last['finished_at']} (code version {last['commit'] or 'unknown'})"
        parts.append(
            f"## Intent {r['intent_id']}: {r['text']}\n\n"
            f"- Reason: {r['reason']}\n- Run: {r['finished_at']}, code version {r['commit'] or 'unknown'}\n"
            f"- Latest run after this one: {status}\n- Models: {', '.join(r['models']) or 'none'}\n"
            f"- Profile: `{json.dumps(r['profile'])}`\n- Expected: `{json.dumps(r['expect'])}`\n"
            f"- Violations: {json.dumps(r['violations'], ensure_ascii=False) if r['violations'] else 'none'}\n"
            f"- Tool calls: {r['tool_calls']}\n\n### Transcript\n\n{transcript_markdown(r['transcript'])}\n")
    return head + ("\n".join(parts) if parts else f"No failures in {len(rows)} runs.\n")


# ---------- files ----------

def readme_with_results(readme: str, rows: list[dict[str, Any]], total_intents: int) -> str:
    """Replace only the text between the two markers."""
    before, rest = readme.split(START)
    _, after = rest.split(END)
    return f"{before}{START}\n{table(rows, total_intents) if rows else NOT_RUN}\n{END}{after}"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_reports(rows: list[dict[str, Any]], total_intents: int) -> None:
    current = latest(rows)
    write(SUMMARY, summary_markdown(current, total_intents))
    write(FAILURES, failures_markdown(rows))
    write(README, readme_with_results(README.read_text(encoding="utf-8"), current, total_intents))
