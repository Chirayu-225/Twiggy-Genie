"""Unit tests for the LLM client and the provider router. No network: httpx mock transports."""

import json

import anyio
import httpx
import pytest

from app.agent.llm import CallRecord, Completion, LLMError, LLMRouter, OpenAICompatProvider


def sse(*chunks: dict) -> bytes:
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


def provider(handler, model="m1", key="k") -> OpenAICompatProvider:
    return OpenAICompatProvider("p", "https://llm.test/v1", key, model, transport=httpx.MockTransport(handler))


def collect(p) -> list:
    async def main():
        return [item async for item in p.stream([{"role": "user", "content": "hi"}], [])]
    return anyio.run(main)


def test_stream_text_tool_call_pieces_and_usage():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, content=sse(
            {"choices": [{"delta": {"content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo"}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "type": "function",
                                                    "function": {"name": "get_menu", "arguments": '{"restaurant'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '_id": "R001"}'},
                                                    "extra_content": {"google": {"thought_signature": "sig"}}}]}}]},
            {"choices": [], "usage": {"prompt_tokens": 120, "completion_tokens": 9}},
        ))

    items = collect(provider(handler))
    assert items[:2] == ["Hel", "lo"]
    done = items[-1]
    assert isinstance(done, Completion) and done.text == "Hello"
    assert (done.input_tokens, done.output_tokens) == (120, 9)
    call = done.tool_calls[0]
    assert (call.id, call.name, json.loads(call.arguments)) == ("c1", "get_menu", {"restaurant_id": "R001"})
    assert call.to_message()["extra_content"] == {"google": {"thought_signature": "sig"}}  # sent back unchanged
    assert seen["body"]["stream"] is True and seen["body"]["stream_options"] == {"include_usage": True}
    assert seen["auth"] == "Bearer k"


def test_whole_tool_calls_without_index():
    def handler(request):
        return httpx.Response(200, content=sse({"choices": [{"delta": {"tool_calls": [
            {"id": "a", "function": {"name": "view_cart", "arguments": "{}"}},
            {"id": "b", "function": {"name": "search_restaurants", "arguments": '{"veg": true}'}},
        ]}}]}))

    calls = collect(provider(handler))[-1].tool_calls
    assert [c.name for c in calls] == ["view_cart", "search_restaurants"]


@pytest.mark.parametrize("response,kind,retry_after", [
    (httpx.Response(429, headers={"retry-after": "7"}, text="slow down"), "rate_limit", 7.0),
    (httpx.Response(429, text='{"error": {"details": [{"retryDelay": "13s"}]}}'), "rate_limit", 13.0),
    (httpx.Response(429, text="no hint"), "rate_limit", None),
    (httpx.Response(503, text="overloaded"), "server", None),
    (httpx.Response(400, text="bad schema"), "client", None),
])
def test_http_errors(response, kind, retry_after):
    with pytest.raises(LLMError) as error:
        collect(provider(lambda request: response))
    assert error.value.kind == kind and error.value.retry_after == retry_after


def test_timeout_and_missing_config():
    def slow(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(LLMError) as error:
        collect(provider(slow))
    assert error.value.kind == "timeout"
    with pytest.raises(LLMError) as error:
        collect(provider(slow, model=""))
    assert error.value.kind == "config"


def test_timeouts_are_8s_connect_and_45s_first_byte():
    timeout = provider(lambda request: httpx.Response(200)).timeout
    assert (timeout.connect, timeout.read) == (8, 45)


# ---------- the model chain, with mock HTTP models ----------

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def http_model(name, model, responses, log):
    """A real OpenAICompatProvider whose HTTP replies come from a list (mock transport)."""
    replies = list(responses)

    def handler(request):
        log.append(model)
        reply = replies.pop(0) if replies else httpx.Response(200, content=sse({"choices": [{"delta": {"content": "ok"}}]}))
        if isinstance(reply, Exception):
            raise reply
        return reply

    return OpenAICompatProvider(name, "https://llm.test/v1", "k", model, transport=httpx.MockTransport(handler))


def answer(text="hi"):
    return httpx.Response(200, content=sse({"choices": [{"delta": {"content": text}}]},
                                           {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}))


class Chain:
    def __init__(self, spec):
        """spec: list of (provider, model, [responses])"""
        self.log, self.slept, self.records, self.clock = [], [], [], Clock()
        models = [http_model(p, m, r, self.log) for p, m, r in spec]

        async def sleep(seconds):
            self.slept.append(seconds)

        self.router = LLMRouter(models, sleep=sleep, clock=self.clock, default_cooldown=60, max_cooldown=900,
                                last_model_max_wait=5, price_in=1.0, price_out=2.0)

    def ask(self):
        async def record(r: CallRecord):
            self.records.append((r.model, r.status, r.error_kind))

        async def main():
            return [item async for item in self.router.stream([{"role": "user", "content": "hi"}], [], record)]

        self.log.clear()
        return anyio.run(main)[-1]


def busy(retry_after=None):
    return httpx.Response(429, headers={"retry-after": str(retry_after)} if retry_after else {}, text="busy")


def test_chain_order_is_gemini_models_then_groq_models():
    chain = Chain([("gemini", "g1", [httpx.Response(503, text="high demand")]), ("gemini", "g2", [busy()]),
                   ("groq", "q1", [httpx.Response(500)]), ("groq", "q2", [answer("from q2")])])
    done = chain.ask()
    assert chain.log == ["g1", "g2", "q1", "q2"] and (done.provider, done.model, done.text) == ("groq", "q2", "from q2")
    assert chain.slept == []  # never waits before moving on
    assert chain.records == [("g1", "error", "server"), ("g2", "error", "rate_limit"),
                             ("q1", "error", "server"), ("q2", "ok", None)]


def test_503_then_next_model_and_cooldown_skip():
    chain = Chain([("gemini", "g1", [httpx.Response(503, text="high demand")]), ("gemini", "g2", [answer(), answer()])])
    assert chain.ask().model == "g2" and chain.log == ["g1", "g2"]
    chain.clock.now += 59  # g1 cools down for the default 60 s
    assert chain.ask().model == "g2" and chain.log == ["g2"]
    chain.clock.now += 2
    assert chain.ask().model == "g1" and chain.log == ["g1"]  # back after the cooldown


def test_retry_after_sets_the_cooldown_with_a_15_minute_cap():
    chain = Chain([("gemini", "g1", [busy(120)]), ("gemini", "g2", [answer()]), ("groq", "q1", [])])
    chain.ask()
    assert [round(e.cooling_until - chain.clock.now) for e in chain.router.entries] == [120, -1000, -1000]
    chain = Chain([("gemini", "g1", [busy(99999)]), ("gemini", "g2", [answer()])])
    chain.ask()
    assert round(chain.router.entries[0].cooling_until - chain.clock.now) == 900


def test_timeout_cools_down_the_model():
    chain = Chain([("gemini", "g1", [httpx.ReadTimeout("slow")]), ("groq", "q1", [answer()])])
    assert chain.ask().model == "q1"
    assert chain.records[0] == ("g1", "error", "timeout") and chain.router.entries[0].cooling_until > chain.clock.now


def test_404_removes_the_model_for_the_process(caplog):
    chain = Chain([("gemini", "gone", [httpx.Response(404, text="not found")]), ("gemini", "g2", [answer(), answer()])])
    assert chain.ask().model == "g2"
    chain.clock.now += 10 ** 6
    assert chain.ask().model == "g2" and chain.log == ["g2"]
    assert chain.router.entries[0].removed
    assert sum("gemini:gone" in r.message for r in caplog.records) == 1


@pytest.mark.parametrize("status", [400, 413, 422])
def test_a_model_specific_4xx_moves_on_without_a_cooldown(status):
    chain = Chain([("gemini", "g1", [httpx.Response(status, text="bad"), answer()]), ("groq", "q1", [answer()])])
    assert chain.ask().model == "q1" and chain.log == ["g1", "q1"]
    assert chain.records == [("g1", "error", "client"), ("q1", "ok", None)]
    assert chain.ask().model == "g1" and chain.slept == []  # free again at once


def test_the_last_model_gets_one_more_try_after_an_empty_reply():
    """Live intent 16: the last model sent an empty reply, and the turn ended with LLM_UNAVAILABLE."""
    chain = Chain([("gemini", "g1", [busy()]), ("groq", "q1", [answer("")]), ("groq", "q2", [answer(""), answer("back")])])
    assert chain.ask().text == "back" and chain.log == ["g1", "q1", "q2", "q2"] and chain.slept == []
    assert chain.records[1:] == [("q1", "error", "empty"), ("q2", "error", "empty"), ("q2", "ok", None)]


def test_two_empty_replies_from_the_last_model_are_an_error():
    chain = Chain([("groq", "q1", [answer(""), answer(""), answer("too late")])])
    with pytest.raises(LLMError) as error:
        chain.ask()
    assert error.value.kind == "empty" and chain.log == ["q1", "q1"]


def test_no_switch_on_a_400_after_text_started():
    class Half:
        name, model = "gemini", "g1"

        async def stream(self, messages, tools):
            yield "Hal"
            raise LLMError("client", "400", 400)

    log = []

    async def main():
        async def record(r):
            pass
        return [i async for i in LLMRouter([Half(), http_model("groq", "q1", [answer()], log)]).stream([], [], record)]

    with pytest.raises(LLMError):
        anyio.run(main)
    assert log == []


def test_a_refused_key_stops_without_fallback():
    chain = Chain([("gemini", "g1", [httpx.Response(401, text="bad key")]), ("groq", "q1", [answer()])])
    with pytest.raises(LLMError) as error:
        chain.ask()
    assert error.value.kind == "client" and chain.log == ["g1"]


def test_only_the_last_model_waits_once_at_most_5_seconds():
    chain = Chain([("gemini", "g1", [busy(30)]), ("groq", "q1", [busy(30), answer("after wait")])])
    assert chain.ask().text == "after wait"
    assert chain.slept == [5] and chain.log == ["g1", "q1", "q1"]
    chain = Chain([("groq", "q1", [busy(2), busy(2)])])
    with pytest.raises(LLMError):
        chain.ask()
    assert chain.slept == [2] and chain.log == ["q1", "q1"]  # one wait, then give up
    assert chain.router.entries[0].cooling_until > chain.clock.now


def test_all_models_failing_or_cooling_raises_at_once():
    chain = Chain([("gemini", "g1", [httpx.Response(503)]), ("groq", "q1", [httpx.Response(502)])])
    with pytest.raises(LLMError) as error:
        chain.ask()
    assert error.value.kind == "server"
    with pytest.raises(LLMError) as error:
        chain.ask()  # both cooling down: no HTTP call at all
    assert error.value.kind == "unavailable" and chain.log == []


def test_no_switch_after_text_started():
    def handler(request):
        return httpx.Response(200, content=b'data: {"choices": [{"delta": {"content": "Hal"}}]}\n\ndata: {broken')

    first = OpenAICompatProvider("gemini", "https://llm.test/v1", "k", "g1", transport=httpx.MockTransport(handler))
    log = []
    second = http_model("groq", "q1", [answer()], log)

    async def main():
        async def record(r):
            pass
        return [i async for i in LLMRouter([first, second], clock=Clock()).stream([], [], record)]

    with pytest.raises(LLMError) as error:
        anyio.run(main)
    assert error.value.kind == "server" and log == []  # text was on screen: no switch


def test_broken_stream_before_text_moves_to_the_next_model():
    log = []
    broken = http_model("gemini", "g1", [httpx.Response(200, content=b"data: {broken\n\n")], log)
    chain = LLMRouter([broken, http_model("groq", "q1", [answer()], log)], clock=Clock())

    async def main():
        async def record(r):
            pass
        return [i async for i in chain.stream([], [], record)]

    assert anyio.run(main)[-1].model == "q1" and log == ["g1", "q1"]


def test_unconfigured_models_are_skipped_and_cost_is_counted():
    log = []
    no_key = OpenAICompatProvider("gemini", "https://llm.test/v1", "", "g1")
    chain_router = LLMRouter([no_key, http_model("groq", "q1", [answer()], log)], clock=Clock(),
                             price_in=1.0, price_out=2.0)
    records = []

    async def main():
        async def record(r):
            records.append((r.model, r.status, r.cost))
        return [i async for i in chain_router.stream([], [], record)]

    assert anyio.run(main)[-1].model == "q1"
    assert records == [("q1", "ok", pytest.approx((3 * 1.0 + 2 * 2.0) / 1e6))]
