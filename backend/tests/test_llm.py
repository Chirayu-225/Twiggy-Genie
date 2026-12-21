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


class Fake:
    def __init__(self, name, outcomes):
        self.name, self.model, self.outcomes, self.calls = name, f"{name}-model", list(outcomes), 0

    async def stream(self, messages, tools):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, LLMError):
            raise outcome
        yield outcome
        yield Completion(outcome, [], self.name, self.model, 3, 2, 5)


def route(*providers, max_wait=20):
    slept, records = [], []

    async def sleep(seconds):
        slept.append(seconds)

    async def record(r: CallRecord):
        records.append((r.provider, r.status, r.error_kind))

    async def main():
        router = LLMRouter(list(providers), sleep=sleep, max_wait=max_wait, price_in=1.0, price_out=2.0)
        return [item async for item in router.stream([], [], record)]

    return anyio.run(main), slept, records


def test_429_waits_once_then_switches():
    a = Fake("a", [LLMError("rate_limit", "x", 429, 60), LLMError("rate_limit", "x", 429, 60)])
    b = Fake("b", ["hi"])
    items, slept, records = route(a, b)
    assert slept == [20] and a.calls == 2 and b.calls == 1
    assert items[-1].provider == "b"
    assert records == [("a", "error", "rate_limit"), ("a", "error", "rate_limit"), ("b", "ok", None)]


def test_429_retry_can_succeed_on_the_same_provider():
    items, slept, _ = route(Fake("a", [LLMError("rate_limit", "x", 429, 2), "ok"]), Fake("b", []))
    assert slept == [2] and items[-1].provider == "a"


@pytest.mark.parametrize("error", [LLMError("server", "x", 503), LLMError("timeout", "x"), LLMError("rate_limit", "x", 429)])
def test_5xx_timeout_and_429_without_hint_switch_at_once(error):
    items, slept, _ = route(Fake("a", [error]), Fake("b", ["hi"]))
    assert slept == [] and items[-1].provider == "b"


def test_unconfigured_provider_is_skipped_and_client_error_stops():
    items, _, records = route(Fake("a", [LLMError("config", "no key")]), Fake("b", ["hi"]))
    assert items[-1].provider == "b" and records == [("b", "ok", None)]
    with pytest.raises(LLMError):
        route(Fake("a", [LLMError("client", "400", 400)]), Fake("b", ["hi"]))


def test_all_providers_failing_raises_and_cost_is_counted():
    with pytest.raises(LLMError):
        route(Fake("a", [LLMError("server", "x", 500)]), Fake("b", [LLMError("server", "x", 500)]))
    costs = []

    async def main():
        router = LLMRouter([Fake("a", ["hi"])], price_in=1.0, price_out=2.0)
        async def record(r):
            costs.append(r.cost)
        return [i async for i in router.stream([], [], record)]

    anyio.run(main)
    assert costs == [pytest.approx((3 * 1.0 + 2 * 2.0) / 1e6)]
