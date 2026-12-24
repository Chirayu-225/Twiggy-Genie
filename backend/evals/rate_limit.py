"""Free-tier limits for the eval run.

RateLimiter answers one question: may this model take a request of this size now? It counts the
rows of the llm_calls table, so the count survives a restart. No limit on the number of requests per
day is set here: the provider decides, and its 429 is the only signal.

EvalRouter has the same stream() method as the app's LLMRouter, so the agent loop does not know
the difference. The app answers "busy" when every model is limited. The eval waits for its own
per-minute limits instead. When every model refuses with a rate limit error, it stops the run, and the
intent gets no result.
"""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import anyio
from sqlalchemy import or_, select

from app.agent.llm import MODEL_SPECIFIC_STATUS, CallRecord, Completion, LLMError, is_empty
from app.config import settings
from app.db import SessionLocal
from app.models import LLMCall

MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)
MARGIN = timedelta(seconds=2)  # the database clock and this computer's clock can differ a little
OUTPUT_RESERVE = 400  # tokens kept free for the answer
TOKENS_PER_CHAR = 0.3  # first guess for JSON-heavy text; replaced by the real ratio after each call
MAX_ERRORS = 6  # failed attempts for one request before the run gives up


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Limits:
    """None means no limit is known."""

    rpm: int | None = None
    tpm: int | None = None
    tpd: int | None = None  # tokens in the last 24 hours


@dataclass(frozen=True)
class PastCall:
    at: datetime
    tokens: int


@dataclass(frozen=True)
class Verdict:
    """kind: ready, wait (per-minute limit), out (tokens of the day used, or refused by the provider for the day) or too_large (never fits in one minute)."""

    kind: str
    until: datetime | None = None


LoadCalls = Callable[[str, str, datetime], list[PastCall]]


def load_calls(provider: str, model: str, since: datetime) -> list[PastCall]:
    """Requests that reached the provider, oldest first. Network errors and 404s never used quota."""
    with SessionLocal() as session:
        rows = session.execute(
            select(LLMCall.created_at, LLMCall.input_tokens, LLMCall.output_tokens)
            .where(LLMCall.provider == provider, LLMCall.model == model, LLMCall.created_at >= since,
                   or_(LLMCall.error_kind.is_(None), LLMCall.error_kind.not_in(("network", "not_found"))))
            .order_by(LLMCall.created_at, LLMCall.id)
        ).all()
    return [PastCall(at, (tokens_in or 0) + (tokens_out or 0)) for at, tokens_in, tokens_out in rows]


def limits_from_settings() -> dict[str, Limits]:
    s = settings
    return {
        "gemini": Limits(s.eval_gemini_rpm, s.eval_gemini_tpm),
        "groq": Limits(s.eval_groq_rpm, s.eval_groq_tpm, s.eval_groq_tpd),
    }


def _token_wait(calls: list[PastCall], tokens: int, limit: int, window: timedelta) -> datetime | None:
    """When enough old calls leave the window for `tokens` to fit. None: it fits now."""
    used = sum(c.tokens for c in calls)
    if used + tokens <= limit:
        return None
    for call in calls:
        used -= call.tokens
        if used + tokens <= limit:
            return call.at + window
    return calls[-1].at + window if calls else None


class RateLimiter:
    def __init__(self, limits: dict[str, Limits], load: LoadCalls = load_calls,
                 clock: Callable[[], datetime] = utc_now) -> None:
        self.limits = limits
        self.load = load
        self.clock = clock
        self.exhausted: dict[tuple[str, str], datetime] = {}  # from a provider's own per-day 429

    def mark_exhausted(self, provider: str, model: str, retry_after: float | None) -> None:
        """The provider itself refused the model for the day."""
        self.exhausted[(provider, model)] = self.clock() + (timedelta(seconds=retry_after) if retry_after else DAY)

    def check(self, provider: str, model: str, tokens: int) -> Verdict:
        limits, now = self.limits.get(provider, Limits()), self.clock()
        if limits.tpm is not None and tokens > limits.tpm:
            return Verdict("too_large")
        until = self.exhausted.get((provider, model))
        if until and until > now:
            return Verdict("out", until)

        window = DAY if limits.tpd is not None else MINUTE + MARGIN
        calls = self.load(provider, model, now - window)
        if limits.tpd is not None and (opens := _token_wait(calls, tokens, limits.tpd, DAY)):
            return Verdict("out", opens + MARGIN)

        recent = [c for c in calls if c.at > now - MINUTE - MARGIN]
        waits: list[datetime] = []
        if limits.rpm is not None and len(recent) >= limits.rpm:
            waits.append(recent[len(recent) - limits.rpm].at + MINUTE)
        if limits.tpm is not None and (opens := _token_wait(recent, tokens, limits.tpm, MINUTE)):
            waits.append(opens)
        return Verdict("wait", max(waits) + MARGIN) if waits else Verdict("ready")


@dataclass
class Stop:
    """Why the run must end. kind: quota, max_calls, auth, unavailable, or oversize
    (only this request is too large for the models that are not rate limited; another intent may fit)."""

    kind: str
    message: str
    resume_at: datetime | None = None


class EvalRouter:
    """Tries the models in chain order. Uses the first one that may take the request now; waits if
    all are at our per-minute limit; sets `stop` and raises if every model is rate limited."""

    def __init__(self, providers: list, limiter: RateLimiter, *, max_calls: int | None = None,
                 sleep: Callable[[float], Awaitable[None]] = anyio.sleep, say: Callable[[str], None] = print) -> None:
        self.providers = list(providers)
        self.limiter = limiter
        self.max_calls = max_calls
        self.sleep = sleep
        self.say = say
        self.calls_made = 0
        self.waited_seconds = 0.0
        self.stop: Stop | None = None
        self.skipped_until: datetime | None = None  # set by the runner when it puts off an oversize intent
        self.last_error: LLMError | None = None
        self._cooling: dict[str, datetime] = {}
        self._removed: set[str] = set()
        self._ratio: dict[str, float] = {}

    @staticmethod
    def label(provider: Any) -> str:
        return f"{provider.name}:{provider.model}"

    def _halt(self, kind: str, message: str, resume_at: datetime | None = None) -> LLMError:
        self.stop = Stop(kind, message, resume_at)
        self.last_error = LLMError(kind, message)
        return self.last_error

    async def _pick(self, chars: int, too_large: set[str], refused: set[str], limited: set[str]) -> Any:
        """The first model that may take the request now. Sleeps through per-minute limits.
        `refused`: models that already failed on this request (HTTP 400 or an empty reply).
        `limited`: models that refused this request with a rate limit error. They are not asked again."""
        while True:
            now = self.limiter.clock()
            waits: list[tuple[datetime, str]] = []
            resumes: list[datetime] = []
            oversize = False
            for provider in self.providers:
                label = self.label(provider)
                if label in self._removed or label in refused:
                    continue
                tokens = int(chars * self._ratio.get(label, TOKENS_PER_CHAR)) + OUTPUT_RESERVE
                verdict = Verdict("too_large") if label in too_large else await anyio.to_thread.run_sync(
                    self.limiter.check, provider.name, provider.model, tokens)
                if verdict.kind == "too_large":
                    oversize = True
                elif verdict.kind == "out":
                    resumes.append(verdict.until)
                elif label in limited and not refused:  # it refused this request with a 429
                    resumes.append(self._cooling[label])
                elif (cooling := self._cooling.get(label, now)) > now or verdict.kind == "wait":
                    waits.append((max(cooling, verdict.until or now), label))
                else:
                    return provider
            if waits:
                until, label = min(waits)
                seconds = max((until - now).total_seconds(), 0.5)
                self.say(f"    waiting {seconds:.0f} s for {label}")
                self.waited_seconds += seconds
                await self.sleep(seconds)
                continue
            if refused:
                raise self.last_error  # as in the app: every model that was free has failed, so the turn fails
            if resumes:
                if oversize:
                    raise self._halt("oversize", "Too large for the models that are not rate limited.", min(resumes))
                raise self._halt("quota", "Every model is rate limited.", min(resumes))
            if oversize:
                raise self._halt("unavailable", "The request is larger than every model's per-minute token limit.")
            raise self._halt("unavailable", "No usable model: check the keys and model names in .env.")

    async def stream(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], record: Callable[[CallRecord], Awaitable[None]]
    ) -> AsyncIterator[str | Completion]:
        chars = len(json.dumps(messages, ensure_ascii=False)) + len(json.dumps(tools, ensure_ascii=False))
        too_large: set[str] = set()
        refused: set[str] = set()
        limited: set[str] = set()
        last_empty, retried_empty = "", False
        for _ in range(MAX_ERRORS):
            if self.max_calls is not None and self.calls_made >= self.max_calls:
                raise self._halt("max_calls", f"Reached --max-calls {self.max_calls}.")
            try:
                provider = await self._pick(chars, too_large, refused, limited)
            except LLMError as error:
                if error.kind != "empty" or retried_empty:
                    raise
                retried_empty = True  # as in the app: no other model is left, so the last one gets one more try
                refused.discard(last_empty)
                continue
            label = self.label(provider)
            self.calls_made += 1
            started = self.limiter.clock()
            sent_text = False
            try:
                async for item in provider.stream(messages, tools):
                    if isinstance(item, Completion):
                        if item.input_tokens:
                            self._ratio[label] = item.input_tokens / chars
                        empty = is_empty(item)
                        await record(CallRecord(
                            provider.name, provider.model, "error" if empty else "ok", item.latency_ms, item.input_tokens, item.output_tokens,
                            ((item.input_tokens or 0) * settings.llm_price_input_per_million
                             + (item.output_tokens or 0) * settings.llm_price_output_per_million) / 1e6,
                            "empty" if empty else None,
                        ))
                        if empty:
                            self.last_error = LLMError("empty", f"{label} returned no text and no tool call")
                            self.say(f"    {label} failed: empty reply")
                            refused.add(label)
                            last_empty = label
                            break
                        yield item
                        return
                    sent_text = sent_text or bool(item.strip())
                    yield item
            except LLMError as error:
                self.last_error = error
                if error.kind == "config":  # no key: no request was sent
                    self.calls_made -= 1
                    self._removed.add(label)
                    continue
                latency = int((self.limiter.clock() - started).total_seconds() * 1000)
                await record(CallRecord(provider.name, provider.model, "error", latency, error_kind=error.kind))
                self.say(f"    {label} failed: {error.kind}" + (f" ({error.status})" if error.status else ""))
                if sent_text:
                    raise
                if error.kind == "not_found":
                    self._removed.add(label)
                elif error.status == 413:
                    too_large.add(label)
                elif error.status in (401, 403) or "api key" in str(error).lower():  # Gemini sends 400 for a bad key
                    raise self._halt("auth", f"{label} refused the API key (HTTP {error.status}).") from error
                elif error.kind == "client":
                    if error.status not in MODEL_SPECIFIC_STATUS:
                        raise
                    refused.add(label)  # the same rule as the app's router: the next model, no cooldown
                elif error.daily:
                    self.limiter.mark_exhausted(provider.name, provider.model, error.retry_after)
                else:
                    seconds = settings.llm_default_cooldown_seconds if error.retry_after is None else error.retry_after
                    self._cooling[label] = self.limiter.clock() + timedelta(
                        seconds=min(seconds, settings.llm_max_cooldown_seconds))
                    if error.kind == "rate_limit":
                        limited.add(label)
        raise self._halt("unavailable", f"{MAX_ERRORS} attempts failed for one request.")
