"""Gemini thought signatures through the real chat route, loop, database and MCP server.

The two providers are the real OpenAICompatProvider with a fake HTTP server behind it:
- Gemini answers 400 if a group of tool calls has no signature on its first call, as the real one does.
- Groq answers 400 if a message has extra_content (stricter than the real one, to prove it is never sent).
"""

import copy
import json

import anyio
import httpx
import httpx2
import pytest
from sqlalchemy import select

from app.agent.llm import DUMMY_SIGNATURE, LLMRouter, OpenAICompatProvider, get_llm_router, messages_for
from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import ChatMessage, LLMCall

MISSING = '[{"error": {"code": 400, "message": "Function call is missing a thought_signature in functionCall parts."}}]'


def call(name, args="{}", id="c1", signature=None):
    piece = {"id": id, "type": "function", "function": {"name": name, "arguments": args}}
    return piece | ({"extra_content": {"google": {"thought_signature": signature}}} if signature else {})


def signatures(messages):
    """One list per assistant message with tool calls: the signature of each call, or None."""
    return [[c.get("extra_content", {}).get("google", {}).get("thought_signature") for c in m["tool_calls"]]
            for m in messages if m.get("tool_calls")]


def reply(*deltas):
    chunks = [{"choices": [{"delta": d}]} for d in deltas] + [{"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 3}}]
    return httpx.Response(200, content="".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n")


class FakeAPI:
    """Plays its replies in order. A reply is a list of stream deltas, or a ready HTTP response."""

    def __init__(self, name, *replies, model=None):
        self.name, self.replies, self.requests = name, list(replies), []
        self.provider = OpenAICompatProvider(name, "https://llm.test/v1", "k", model or f"{name}-model",
                                             transport=httpx.MockTransport(self.handle))

    def handle(self, request):
        messages = json.loads(request.content)["messages"]
        self.requests.append(messages)
        if self.name == "gemini" and any(not group[0] for group in signatures(messages)):
            return httpx.Response(400, text=MISSING)
        if self.name == "groq" and "extra_content" in request.content.decode():
            return httpx.Response(400, text="unknown field extra_content")
        answer = self.replies.pop(0)
        return answer if isinstance(answer, httpx.Response) else reply(*answer)


@pytest.fixture
def chat(live_url, monkeypatch):
    monkeypatch.setattr(settings, "mcp_internal_url", f"{live_url}/mcp")
    with httpx2.Client(base_url=live_url, timeout=60) as http:
        body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
        headers = {"Authorization": f"Bearer {http.post('/api/eval/token', json=body).json()['token']}"}

        def send(message, *apis, conversation_id=None):
            router = LLMRouter([a.provider for a in apis], clock=lambda: 0.0)
            app.dependency_overrides[get_llm_router] = lambda: router
            json_body = {"message": message} | ({"conversation_id": conversation_id} if conversation_id else {})
            response = http.post("/api/chat", headers=headers, json=json_body)
            events = [dict(line.split(": ", 1) for line in block.split("\n")) for block in response.text.strip().split("\n\n")]
            return [(e["event"], json.loads(e["data"])) for e in events]

        yield send
    app.dependency_overrides.pop(get_llm_router, None)


def text(events):
    return "".join(d["text"] for k, d in events if k == "text_delta")


def rows(model, events):
    with SessionLocal() as session:
        return session.scalars(select(model).where(model.conversation_id == events[0][1]["conversation_id"]).order_by(model.id)).all()


BUSY = httpx.Response(503, text="high demand")


# ---------- the whole way: stream, loop, database, next request ----------

def test_signature_round_trip_through_the_database(chat):
    first = FakeAPI("gemini", [{"tool_calls": [call("view_cart", signature="REAL+/=1")]}], [{"content": "Empty cart."}])
    events = chat("what is in my cart", first)
    assert text(events) == "Empty cart." and signatures(first.requests[1]) == [["REAL+/=1"]]  # inside the turn
    saved = [m.tool_calls for m in rows(ChatMessage, events) if m.tool_calls]
    assert saved[0][0]["extra_content"] == {"google": {"thought_signature": "REAL+/=1"}}

    # A new turn with a new client object: the history can come only from the database.
    second = FakeAPI("gemini", [{"content": "Hi."}])
    assert text(chat("hello", second, conversation_id=events[0][1]["conversation_id"])) == "Hi."
    assert signatures(second.requests[0]) == [["REAL+/=1"]]


def test_gemini_to_groq_to_gemini_in_one_turn(chat):
    """The live failure: a Groq model made a call, and the next request went to Gemini."""
    gemini = FakeAPI("gemini", [{"tool_calls": [call("view_cart", signature="REAL")]}], BUSY)
    groq = FakeAPI("groq", [{"tool_calls": [call("search_restaurants", id="fc_1")]}])
    gemini_2 = FakeAPI("gemini", [{"content": "Done."}], model="gemini-b")
    # Call 1: gemini. Call 2: gemini is busy, so groq. Call 3: groq has a 503, so gemini-b.
    groq.replies.append(BUSY)
    events = chat("find food", gemini, groq, gemini_2)
    assert text(events) == "Done." and "error" not in [k for k, _ in events]
    assert all("extra_content" not in c for m in groq.requests[0] if m.get("tool_calls") for c in m["tool_calls"])
    assert signatures(gemini_2.requests[0]) == [["REAL"], [DUMMY_SIGNATURE]]  # real one kept, dummy only where none
    saved = [m.tool_calls[0] for m in rows(ChatMessage, events) if m.tool_calls]
    assert "extra_content" not in saved[1]  # the dummy is added to the request, never stored


def test_groq_only_history_can_continue_on_gemini(chat):
    groq = FakeAPI("groq", [{"tool_calls": [call("view_cart", id="fc_1")]}], [{"content": "Empty."}])
    events = chat("cart?", groq)
    gemini = FakeAPI("gemini", [{"content": "Hello."}])
    assert text(chat("hi", gemini, conversation_id=events[0][1]["conversation_id"])) == "Hello."
    assert signatures(gemini.requests[0]) == [[DUMMY_SIGNATURE]]


def test_a_400_moves_to_the_next_model_and_is_recorded(chat):
    gemini = FakeAPI("gemini", httpx.Response(400, text=MISSING), [{"content": "Back."}])
    groq = FakeAPI("groq", [{"tool_calls": [call("view_cart", id="fc_1")]}])
    events = chat("cart?", gemini, groq)
    assert text(events) == "Back."  # no cooldown: gemini gets the very next request
    assert [(r.provider, r.status, r.error_kind) for r in rows(LLMCall, events)] == [
        ("gemini", "error", "client"), ("groq", "ok", None), ("gemini", "ok", None)]


def test_llm_unavailable_when_every_model_answers_400(chat):
    apis = [FakeAPI(n, httpx.Response(400, text="bad")) for n in ("gemini", "groq")]
    events = chat("hi", *apis)
    assert [k for k, _ in events] == ["start", "error", "done"] and events[1][1]["code"] == "LLM_UNAVAILABLE"
    assert [r.status for r in rows(LLMCall, events)] == ["error", "error"]


def test_an_empty_reply_after_a_tool_call_moves_to_the_next_model(chat):
    """Live intent 2: after add_to_cart a Groq model sent HTTP 200 with no text and no tool call."""
    first = FakeAPI("groq", [{"tool_calls": [call("view_cart", id="fc_1")]}], [{"content": ""}], model="a")
    second = FakeAPI("groq", [{"content": "Your cart is empty."}], model="b")
    events = chat("cart?", first, second)
    assert text(events) == "Your cart is empty."
    assert [(r.model, r.status, r.error_kind) for r in rows(LLMCall, events)] == [
        ("a", "ok", None), ("a", "error", "empty"), ("b", "ok", None)]
    assert all(m.content or m.tool_calls for m in rows(ChatMessage, events))  # no empty message is stored


def test_only_empty_replies_give_an_error_and_not_silence(chat):
    events = chat("hi", FakeAPI("groq", [{"content": ""}]), FakeAPI("gemini", [{"content": " \n"}], [{"content": ""}]))
    assert events[-2][0] == "error" and events[-2][1] | {"message": ""} == {
        "code": "LLM_UNAVAILABLE", "message": "", "kind": "empty"}


# ---------- streamed signatures ----------

@pytest.mark.parametrize("pieces", [
    [{"index": 0, **call("view_cart", signature="S")}],  # all in one piece
    [{"index": 0, **call("view_cart", "")}, {"index": 0, "function": {"arguments": "{}"}},
     {"index": 0, "extra_content": {"google": {"thought_signature": "S"}}}],  # in the last piece
    [call("view_cart"), {"extra_content": {"google": {"thought_signature": "S"}}}],  # a later piece with no index and no id
    [{"index": 0, **call("view_cart", signature="S")}, {"index": 0, "extra_content": {"google": {}}}],  # not erased
    [{"index": 0, **call("view_cart", signature="S")}, {"index": 0, "extra_content": None}],
])
def test_streamed_signature(pieces):
    api = FakeAPI("gemini", [{"tool_calls": [p]} for p in pieces])

    async def main():
        return [item async for item in api.provider.stream([{"role": "user", "content": "hi"}], [])]

    calls = anyio.run(main)[-1].tool_calls
    assert len(calls) == 1 and signatures([{"tool_calls": [calls[0].to_message()]}]) == [["S"]]


# ---------- the request for each provider ----------

def test_parallel_calls_with_a_real_signature_are_left_as_they_are():
    history = [{"role": "assistant", "content": "", "tool_calls": [call("a", signature="S"), call("b", id="c2")]}]
    assert messages_for("gemini", history) == history


def test_messages_for_does_not_change_the_history_and_keeps_other_extra_fields():
    history = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "", "tool_calls": [
        call("a") | {"extra_content": {"google": {"other": 1}}}, call("b", id="c2")]}]
    before = copy.deepcopy(history)
    sent = messages_for("gemini", history)
    assert signatures(sent) == [[DUMMY_SIGNATURE, DUMMY_SIGNATURE]]
    assert sent[1]["tool_calls"][0]["extra_content"]["google"]["other"] == 1
    assert "extra_content" not in json.dumps(messages_for("groq", history)) and history == before
