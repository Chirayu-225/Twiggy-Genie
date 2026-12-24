"""Run the 40 sample intents through the real Genie agent, and report the results.

Run from the backend folder:
    python scripts/eval.py --limit 1            # one intent, to check the setup
    python scripts/eval.py --resume             # all intents that have no result yet
    python scripts/eval.py --intents 1,5,11     # these intents (again)
    python scripts/eval.py --resume --max-calls 30
    python scripts/eval.py --file ../data/intents_hinglish.json   # another intent file, with its own results
    python scripts/eval.py --report             # write the summary, the failure log and the README table

Needs DATABASE_URL (migrated and seeded) and the LLM keys in .env. No server has to run: the
script starts the app itself on a free local port. The eval users stay in the database, because
the token counts come from their llm_calls rows.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent.llm import build_router  # noqa: E402
from app.config import settings  # noqa: E402
from evals import report  # noqa: E402


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def id_list(value: str) -> list[int]:
    return [int(part) for part in value.split(",") if part.strip()]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run or report the Twiggy Genie eval.")
    parser.add_argument("--intents", type=id_list, help="comma list of intent ids")
    parser.add_argument("--limit", type=positive, help="play at most N intents")
    parser.add_argument("--resume", action="store_true", help="skip intents that already have a result")
    parser.add_argument("--max-calls", type=positive, help="stop after N LLM requests in this run")
    parser.add_argument("--file", type=Path, help="play this intent file. The results go to their own file in data/, and the "
                        "reports and the README do not change")
    parser.add_argument("--report", action="store_true", help="write the reports; plays nothing")
    args = parser.parse_args(argv)
    if args.report and args.file:
        parser.error("--report works only for the main intent file")
    return args


def code_version() -> str:
    """Short commit hash, with '+changes' if tracked files differ from it."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=report.ROOT, capture_output=True, text=True, check=True).stdout.strip()
    try:
        # The reports change after every run, so they do not count as code changes.
        dirty = git("status", "--porcelain", "--untracked-files=no", "--", "backend", "data")
        return git("rev-parse", "--short", "HEAD") + ("+changes" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return ""


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # a Windows console may not know the rupee sign
    args = parse_args(argv)
    intents = json.loads((args.file or report.INTENTS).read_text(encoding="utf-8"))
    results = report.RESULTS.with_name(f"eval_results_{args.file.stem}.jsonl") if args.file else report.RESULTS
    rows = report.load_results(results)

    if args.report:
        report.write_reports(rows, len(intents))
        print(report.table(report.latest(rows), len(intents)) if rows else "Not run yet: data/eval_results.jsonl has no results.")
        print("Wrote docs/eval_summary.md, docs/eval_failures.md and the Evals table in README.md")
        return 0

    try:
        chosen = report.select_intents(intents, rows, ids=args.intents, resume=args.resume, limit=args.limit)
    except ValueError as error:
        print(error)
        return 2
    if not chosen:
        print("Nothing to run: every chosen intent already has a result.")
        return 0

    # Imported here, so --report works without a database.
    from evals.rate_limit import EvalRouter, RateLimiter, limits_from_settings
    from evals.runner import run_all

    keys = {"gemini": settings.gemini_api_key, "groq": settings.groq_api_key}
    providers = [e.provider for e in build_router().entries if keys[e.provider.name].get_secret_value()]
    if not providers:
        print("No usable model. Set the API keys, GEMINI_MODELS and GROQ_MODELS in .env.")
        return 2
    router = EvalRouter(providers, RateLimiter(limits_from_settings()), max_calls=args.max_calls)
    left = [i["id"] for i in chosen]

    def save(result: dict) -> None:
        report.append_result(result, results)
        left.remove(result["intent_id"])

    try:
        run_all(chosen, router, save, code_version())
    except KeyboardInterrupt:
        print("\nStopped by the user. The current intent is not saved.")
    finally:
        if not args.file:
            report.write(report.FAILURES, report.failures_markdown(report.load_results(results)))

    print(f"\nFinished {len(chosen) - len(left)} of {len(chosen)} chosen intents with {router.calls_made} LLM requests.")
    if left:
        if router.stop:
            print(f"Stopped: {router.stop.message}")
        resume_at = router.stop.resume_at if router.stop else router.skipped_until
        if resume_at:
            print(f"Resume after {resume_at.astimezone():%d %b %Y %H:%M} (local time).")
        ids = ",".join(map(str, left))
        # Not --resume: it skips an intent that has an old result, also when this run did not reach it.
        file = f' --file "{args.file}"' if args.file else ""
        print(f"{len(left)} left: {ids}. Continue with: python scripts/eval.py --intents {ids}{file}")
    print(f"Results: {results}" if args.file else "Next: python scripts/eval.py --report")
    return 1 if router.stop and router.stop.kind in ("auth", "unavailable") else 0


if __name__ == "__main__":
    sys.exit(main())
