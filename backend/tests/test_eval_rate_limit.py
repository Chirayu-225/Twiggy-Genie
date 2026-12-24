"""M6: the free-tier rate limiter and the eval router, with a fake clock. No real LLM and no real waiting."""

from datetime import datetime, timedelta, timezone

import anyio
import pytest
from pydantic import SecretStr

from app.agent.llm import Completion, LLMError, OpenAICompatProvider, error_from_response
from app.db import SessionLocal
from app.models import Conversation, LLMCall, User
from evals.rate_limit import EvalRouter, Limits, PastCall, RateLimiter, load_calls

NOON = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
GROQ = Limits(rpm=10, tpm=8000, tpd=200_000)
GEMINI = Limits(rpm=5, tpm=250_000)


class World:
    """A clock that moves only when someone sleeps, and a list in place of the llm_calls table."""

    def __init__(self):
        self.now = NOON
        self.calls: dict[tuple[str, str], list[PastCall]] = {}
        self.slept: list[float] = []

    def clock(self):
        return self.now

    async def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)

    def load(self, provider, model, since):
        return [c for c in self.calls.get((provider, model), []) if c.at >= since]

    def add(self, provider, model, seconds_ago, tokens=0, times=1):
        rows = self.calls.setdefault((provider, model), [])
        rows += [PastCall(self.now - timedelta(seconds=seconds_ago), tokens)] * times
        rows.sort(key=lambda c: c.at)

    def limiter(self):
        return RateLimiter({"groq": GROQ, "gemini": GEMINI}, self.load, self.clock)


@pytest.fixture
def world():
    return World()


def test_ready_when_nothing_was_used(world):
    assert world.limiter().check("groq", "m", 3000).kind == "ready"


def test_waits_for_requests_per_minute(world):
    world.add("gemini", "m", 50)
    world.add("gemini", "m", 10, times=4)
    verdict = world.limiter().check("gemini", "m", 100)
    assert verdict.kind == "wait" and verdict.until == NOON + timedelta(seconds=12)  # 60 - 50, plus the 2 s margin
    assert world.limiter().check("gemini", "other", 100).kind == "ready"  # limits are per model


def test_waits_for_tokens_per_minute(world):
    world.add("groq", "m", 40, tokens=3000)
    world.add("groq", "m", 20, tokens=4000)
    limiter = world.limiter()
    assert limiter.check("groq", "m", 1000).kind == "ready"  # exactly 8000
    assert limiter.check("groq", "m", 1001).until == NOON + timedelta(seconds=22)  # the first call leaves
    assert limiter.check("groq", "m", 4500).until == NOON + timedelta(seconds=42)  # both must leave


def test_a_request_above_the_minute_limit_never_fits(world):
    assert world.limiter().check("groq", "m", 8001).kind == "too_large"


def test_groq_tokens_per_day(world):
    world.add("groq", "m", 7200, tokens=6000, times=33)  # 198,000
    limiter = world.limiter()
    assert limiter.check("groq", "m", 2000).kind == "ready"
    assert limiter.check("groq", "m", 3000).kind == "out"


def test_the_count_comes_from_the_database_so_a_restart_keeps_it():
    now = datetime.now(timezone.utc)
    with SessionLocal() as session, session.begin():
        user = User(token_hash="eval-limit-test", city="Pune")
        session.add(user)
        session.flush()
        chat = Conversation(user_id=user.id, title="t")
        session.add(chat)
        session.flush()
        for status, kind in (("ok", None), ("error", "rate_limit"), ("error", "network"), ("error", "not_found")):
            session.add(LLMCall(conversation_id=chat.id, turn=1, provider="groq", model="restart-test", status=status,
                                error_kind=kind, input_tokens=100, output_tokens=20, latency_ms=1, cost=0))
    calls = load_calls("groq", "restart-test", now - timedelta(minutes=5))
    assert len(calls) == 2 and calls[0].tokens == 120  # network errors and 404s used no quota
    for _ in range(2):  # a new limiter object is what a restart gives
        assert RateLimiter({"groq": Limits(rpm=2)}).check("groq", "restart-test", 1).kind == "wait"
        assert RateLimiter({"groq": Limits(tpd=250)}).check("groq", "restart-test", 11).kind == "out"


# ---------- router ----------

class FakeModel:
    def __init__(self, world, name, model, replies=()):
        self.world, self.name, self.model, self.replies, self.asked = world, name, model, list(replies), 0

    async def stream(self, messages, tools):
        self.asked += 1
        reply = self.replies.pop(0) if self.replies else "ok"
        if isinstance(reply, LLMError):
            raise reply
        self.world.add(self.name, self.model, 0, tokens=110)
        yield reply
        yield Completion(reply, [], self.name, self.model, 100, 10, 5)


def ask(router, text="hi"):
    records, out = [], []

    async def record(call):
        records.append(call)

    async def go():
        async for item in router.stream([{"role": "user", "content": text}], [], record):
            out.append(item)

    anyio.run(go)
    return out[-1], records


def make_router(world, *models, **options):
    return EvalRouter(list(models), world.limiter(), sleep=world.sleep, say=lambda _: None, **options)


def test_router_uses_the_next_model_before_it_waits(world):
    first, second = FakeModel(world, "gemini", "a"), FakeModel(world, "groq", "b")
    world.add("gemini", "a", 10, times=5)
    answer, records = ask(make_router(world, first, second))
    assert answer.model == "b" and first.asked == 0 and world.slept == [] and records[0].status == "ok"


def test_router_waits_when_every_model_is_at_a_minute_limit(world):
    model = FakeModel(world, "gemini", "a")
    world.add("gemini", "a", 10, times=5)
    router = make_router(world, model)
    answer, _ = ask(router)
    assert answer.text == "ok" and world.slept == [52.0] and router.waited_seconds == 52.0 and router.stop is None


def test_router_stops_when_only_a_too_small_model_has_quota_left(world):
    big, small = FakeModel(world, "gemini", "a"), FakeModel(world, "groq", "b")
    router = make_router(world, big, small)
    router.limiter.mark_exhausted("gemini", "a", 7200)
    with pytest.raises(LLMError):
        ask(router, "x" * 40_000)
    assert router.stop.kind == "oversize" and router.stop.resume_at == NOON + timedelta(hours=2)
    assert small.asked == 0


def test_router_stops_at_max_calls(world):
    model = FakeModel(world, "groq", "b")
    router = make_router(world, model, max_calls=2)
    ask(router), ask(router)
    with pytest.raises(LLMError):
        ask(router)
    assert router.stop.kind == "max_calls" and model.asked == router.calls_made == 2


def test_a_daily_429_moves_on_and_is_remembered(world):
    daily = LLMError("rate_limit", "per day", 429, retry_after=7200, daily=True)
    first, second = FakeModel(world, "gemini", "a", [daily]), FakeModel(world, "groq", "b")
    router = make_router(world, first, second)
    answer, records = ask(router)
    assert answer.model == "b" and [r.status for r in records] == ["error", "ok"] and world.slept == []
    ask(router)
    assert first.asked == 1  # not asked again before the time that the provider gave


def slow_down(retry_after=None, daily=False):
    return LLMError("rate_limit", "slow down", 429, retry_after=retry_after, daily=daily)


@pytest.mark.parametrize("a, b", [((17, False), (30, False)), ((None, True), (30, False)), ((7200, True), (3600, True))])
def test_router_stops_when_every_model_refuses_with_a_rate_limit(world, a, b):
    models = FakeModel(world, "gemini", "a", [slow_down(*a)] * 9), FakeModel(world, "groq", "b", [slow_down(*b)] * 9)
    router = make_router(world, *models)
    with pytest.raises(LLMError) as error:
        ask(router)
    assert error.value.kind == "quota" and router.stop.kind == "quota" and "rate limited" in router.stop.message
    assert [m.asked for m in models] == [1, 1] and world.slept == []  # each model is asked once, with no wait
    assert router.stop.resume_at == NOON + timedelta(seconds=min(a[0] or 86400, b[0] or 86400))


def test_a_429_from_one_model_does_not_stop_the_run(world):
    first, second = FakeModel(world, "gemini", "a", [slow_down(17)]), FakeModel(world, "groq", "b")
    router = make_router(world, first, second)
    assert ask(router)[0].model == "b" and router.stop is None
    world.now += timedelta(seconds=20)
    assert ask(router)[0].model == "a"  # the pause is over


def test_a_model_that_cools_from_an_earlier_request_gets_a_new_chance(world):
    first = FakeModel(world, "gemini", "a", [slow_down(17)])
    second = FakeModel(world, "groq", "b", ["ok", slow_down(300)])
    router = make_router(world, first, second)
    assert ask(router)[0].model == "b"
    assert ask(router)[0].model == "a" and world.slept == [17.0] and router.stop is None


def test_no_number_of_requests_stops_the_run(world):
    """The old caps were 20 (Gemini) and 100 (Groq) requests per day."""
    world.add("gemini", "a", 7200, times=5000)
    world.add("groq", "b", 7200, tokens=1, times=5000)
    for provider in ("gemini", "groq"):
        assert world.limiter().check(provider, "ab"[provider == "groq"], 100).kind == "ready"
    from app.config import Settings
    assert not [name for name in Settings.model_fields if name.endswith("_rpd")]


def test_413_tries_another_model_for_this_request_only(world):
    first, second = FakeModel(world, "groq", "a", [LLMError("client", "too large", 413)]), FakeModel(world, "groq", "b")
    router = make_router(world, first, second)
    assert ask(router)[0].model == "b" and ask(router)[0].model == "a"


def test_bad_key_stops_the_run_and_the_key_is_not_shown(world):
    model = FakeModel(world, "gemini", "a", [LLMError("client", "400 API key not valid", 400)])
    router = make_router(world, model)
    with pytest.raises(LLMError):
        ask(router)
    assert router.stop.kind == "auth"
    real = OpenAICompatProvider("groq", "https://example.invalid", SecretStr("sk-test-key").get_secret_value(), "m")
    assert "sk-test-key" not in EvalRouter.label(real)


def test_a_400_or_an_empty_reply_moves_on_for_this_request_only(world):
    for bad, kind in ((LLMError("client", "400 missing thought_signature", 400), "client"), ("", "empty")):
        first, second = FakeModel(world, "gemini", "a", [bad]), FakeModel(world, "groq", "b")
        router = make_router(world, first, second)
        answer, records = ask(router)
        assert answer.model == "b" and [(r.status, r.error_kind) for r in records] == [("error", kind), ("ok", None)]
        assert ask(router)[0].model == "a" and world.slept == [] and router.stop is None


@pytest.mark.parametrize("replies, asked, fine", [(["", "ok"], 2, True), (["", "", "ok"], 2, False)])
def test_the_last_model_gets_one_more_try_after_an_empty_reply(world, replies, asked, fine):
    first, last = FakeModel(world, "gemini", "a", [""] * 5), FakeModel(world, "groq", "b", replies)
    router = make_router(world, first, last)
    if fine:
        assert ask(router)[0].model == "b"
    else:
        with pytest.raises(LLMError) as error:
            ask(router)
        assert error.value.kind == "empty" and router.stop is None  # a real failure, so the runner saves it
    assert (first.asked, last.asked) == (1, asked)


def test_an_invalid_request_goes_up_without_a_stop(world):
    router = make_router(world, FakeModel(world, "groq", "a", [LLMError("client", "tool_use_failed", 400)]))
    with pytest.raises(LLMError):
        ask(router)
    assert router.stop is None  # the runner saves this as a failed intent


def test_gives_up_after_repeated_server_errors(world):
    router = make_router(world, FakeModel(world, "groq", "a", [LLMError("server", "500", 500)] * 10))
    with pytest.raises(LLMError):
        ask(router)
    assert router.stop.kind == "unavailable" and router.calls_made == 6


@pytest.mark.parametrize("body, daily", [
    ("Rate limit reached on requests per day (RPD): Limit 100", True),
    ("Rate limit reached on tokens per day (TPD): Limit 200000", True),
    ("x" * 400 + '"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"', True),
    ("Rate limit reached on tokens per minute (TPM): Limit 8000", False),
    ('"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"', False),
])
def test_per_day_429_is_recognised(body, daily):
    assert error_from_response(429, {}, body).daily is daily
