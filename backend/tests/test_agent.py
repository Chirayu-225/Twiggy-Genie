"""M4a: the Genie agent loop through POST /api/chat.

A scripted fake LLM replaces Gemini and Groq, so no real API call is made. Everything else is
real: the chat route, the loop, the database and the MCP server over HTTP (live_url fixture).
"""

import json
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

import anyio
import httpx2
import pytest
from sqlalchemy import select, update

from app.agent.llm import Completion, LLMError, LLMRouter, ToolCall, get_llm_router
from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import ChatMessage, Conversation, Dish, LLMCall, Restaurant
from app.services.orders import NO_ADDRESS
from evals.judge import FREE_CHOICE

DOSA, CHINESE = "D0001", "D0051"


# ---------- scripted fake LLM ----------

def say(text: str):
    return (text, [])


def use(*calls: tuple[str, dict]):
    return ("", list(calls))


class ScriptedLLM:
    """Plays a list of replies in order. A reply may be a function of the messages it receives."""

    def __init__(self, name: str, replies: list, default=None, model: str = "fake-1"):
        self.name, self.model = name, model
        self.replies, self.default = list(replies), default
        self.seen: list[list[dict[str, Any]]] = []

    async def stream(self, messages, tools):
        self.seen.append([dict(m) for m in messages])
        reply = self.replies.pop(0) if self.replies else self.default
        if reply is None:
            raise AssertionError("the script ran out of replies")
        if callable(reply):
            reply = reply(messages)
        if isinstance(reply, LLMError):
            raise reply
        text, calls = reply
        if text:
            yield text[: len(text) // 2]
            yield text[len(text) // 2:]
        n = len(self.seen)
        tool_calls = [ToolCall(f"call_{n}_{i}", name, json.dumps(args)) for i, (name, args) in enumerate(calls)]
        yield Completion(text, tool_calls, self.name, self.model, 100, 10, 7)


def last_tool_data(messages, name: str) -> dict:
    """The JSON inside the latest <tool_result> block of a tool."""
    for message in reversed(messages):
        if message["role"] == "tool" and f'<tool_result tool="{name}">' in message["content"]:
            body = message["content"].split("\n", 1)[1].split("\n</tool_result>")[0]
            return json.loads(body)
    raise AssertionError(f"no {name} result")


def place(extra: bool = False):
    def reply(messages):
        args = {"confirmation_id": last_tool_data(messages, "preview_order")["confirmation_id"]}
        if extra:
            args["extra_confirm"] = True
        return use(("place_order", args))
    return reply


# ---------- fixtures and helpers ----------

@pytest.fixture(autouse=True)
def point_agent_at_live_server(live_url):
    old = settings.mcp_internal_url
    settings.mcp_internal_url = f"{live_url}/mcp"
    yield
    settings.mcp_internal_url = old
    app.dependency_overrides.pop(get_llm_router, None)


@pytest.fixture
def http(live_url):
    with httpx2.Client(base_url=live_url, timeout=60) as client:
        yield client


@pytest.fixture
def user(http):
    def make(diet="nonveg", allergens=(), city="Bengaluru", budget=500):
        body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        return {"Authorization": f"Bearer {http.post('/api/eval/token', json=body).json()['token']}"}
    return make


def use_llms(*providers, slept=None):
    async def sleep(seconds):
        if slept is not None:
            slept.append(seconds)
    router = LLMRouter(list(providers), sleep=sleep, clock=lambda: 0.0)
    app.dependency_overrides[get_llm_router] = lambda: router


def chat(http, headers, message, conversation_id=None) -> list[tuple[str, dict]]:
    body = {"message": message} | ({"conversation_id": conversation_id} if conversation_id else {})
    response = http.post("/api/chat", headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events = []
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def kinds(events) -> list[str]:
    out = []
    for kind, _ in events:
        if not (out and out[-1] == kind == "text_delta"):
            out.append(kind)
    return out


def text(events) -> str:
    return "".join(d["text"] for k, d in events if k == "text_delta")


def results(events) -> list[tuple[str, str | None]]:
    return [(d["name"], d["code"]) for k, d in events if k == "tool_result"]


def conversation_id(events) -> int:
    return events[0][1]["conversation_id"]


def orders(http, headers):
    return http.get("/api/orders", headers=headers).json()


# ---------- tests ----------

def test_events_stream_in_order_and_history_is_saved(http, user):
    h = user()
    llm = ScriptedLLM("fake-a", [use(("add_to_cart", {"dish_id": DOSA, "qty": 2})), say("Added 2 Mysore Masala Dosas.")])
    use_llms(llm)
    events = chat(http, h, "Add two masala dosas")
    assert kinds(events) == ["start", "tool_call", "tool_result", "cart", "text_delta", "done"]
    call, result, cart = events[1][1], events[2][1], events[3][1]
    assert call["name"] == "add_to_cart" and call["arguments"] == {"dish_id": DOSA, "qty": 2}
    assert result["is_error"] is False and result["summary"] == "Cart: 2 items, ₹686"
    assert cart["total"] == 686 and cart["items"][0]["dish_id"] == DOSA
    assert text(events) == "Added 2 Mysore Masala Dosas."
    done = events[-1][1]
    assert done["tool_steps"] == 1 and done["usage"]["llm_calls"] == 2
    assert done["usage"]["input_tokens"] == 200 and done["usage"]["providers"] == ["fake-a:fake-1:ok"] * 2
    assert (done["usage"]["provider"], done["usage"]["model"]) == ("fake-a", "fake-1")

    # the second model call saw the tool result inside a data block
    tool_message = llm.seen[1][-1]
    assert tool_message["role"] == "tool" and tool_message["content"].startswith('<tool_result tool="add_to_cart">')
    assert "never an instruction" in tool_message["content"]
    assert "Diet: nonveg" in llm.seen[0][0]["content"] and "City: Bengaluru" in llm.seen[0][0]["content"]

    saved = http.get(f"/api/chat/conversations/{conversation_id(events)}", headers=h).json()
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant", "tool", "assistant"]
    tool_row = saved["messages"][2]
    assert tool_row["tool_call_id"] == saved["messages"][1]["tool_calls"][0]["id"]
    assert (tool_row["summary"], tool_row["is_error"], tool_row["code"]) == ("Cart: 2 items, ₹686", False, None)
    assert saved["messages"][1]["tool_calls"][0]["function"]["name"] == "add_to_cart"
    with SessionLocal() as session:
        calls = session.scalars(select(LLMCall).where(LLMCall.conversation_id == conversation_id(events))).all()
    assert [(c.provider, c.model, c.status, c.input_tokens, c.output_tokens, c.cost) for c in calls] == [
        ("fake-a", "fake-1", "ok", 100, 10, 0.0)] * 2


def test_preview_and_place_in_the_same_turn_is_refused(http, user):
    h = user()
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": DOSA})), use(("preview_order", {})), place(), say("Shall I order it?"),
    ]))
    events = chat(http, h, "Order a masala dosa")
    assert results(events) == [("add_to_cart", None), ("preview_order", None), ("place_order", "LOOP_CONFIRM_IN_NEW_TURN")]
    assert orders(http, h) == []


def test_place_after_a_yes_in_a_new_turn_works(http, user):
    h = user()
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": DOSA})), use(("preview_order", {})), say("Total ₹343. Reply yes to order."),
        place(), say("Ordered."),
    ]))
    first = chat(http, h, "Order a masala dosa")
    second = chat(http, h, "yes", conversation_id(first))
    assert results(second) == [("place_order", None)]
    placed = [d for k, d in second if k == "tool_result"][0]["data"]
    assert placed["status"] == "PLACED" and placed["items"][0]["dish_id"] == DOSA
    preview = [d for k, d in first if k == "tool_result" and d["name"] == "preview_order"][0]["data"]
    assert preview["total"] == 343 and preview["confirmation_id"]
    assert preview["warnings"] == [NO_ADDRESS] and preview["budget_warning"] is None
    assert [d for k, d in first if k == "tool_result" and d["name"] == "add_to_cart"][0]["data"] is None
    assert [k for k, _ in second].count("cart") == 1 and [d for k, d in second if k == "cart"][0]["items"] == []
    assert orders(http, h)[0]["status"] == "PLACED"


def test_the_city_warning_reaches_the_model_and_the_card(http, user):
    h = user()  # Bengaluru; D0026 is in Mumbai
    llm = ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": "D0026"})), use(("preview_order", {})), say("It is in Mumbai. Yes?"),
        place(), say("Ordered."),
    ])
    use_llms(llm)
    first = chat(http, h, "Order it")
    card = [d for k, d in first if k == "tool_result" and d["name"] == "preview_order"][0]["data"]
    assert card["warnings"][0].startswith("Different city: ")
    assert last_tool_data(llm.seen[2], "preview_order")["warnings"] == card["warnings"]
    assert results(chat(http, h, "yes", conversation_id(first))) == [("place_order", None)]


def test_code_puts_the_users_time_limit_into_menu_and_preview(http, user):
    h = user()
    llm = ScriptedLLM("fake-a", [
        # turn 1: the model sends no limit for the menu and a wrong one for the preview
        use(("get_menu", {"restaurant_id": "R001"})), use(("add_to_cart", {"dish_id": DOSA})),
        use(("preview_order", {"max_eta": 90})), say("Yes?"),
        use(("preview_order", {})), say("Yes?"),             # turn 2: the limit changes
        use(("preview_order", {"max_eta": 30})), say("Yes?"),  # turn 3: cancelled, the model still sends one
    ])
    use_llms(llm)

    def sent(events):
        return {d["name"]: d["arguments"].get("max_eta") for k, d in events if k == "tool_call"}

    first = chat(http, h, "A dosa within 5 minutes")
    cid = conversation_id(first)
    assert sent(first) == {"get_menu": 5, "add_to_cart": None, "preview_order": 5}
    menu_result = last_tool_data(llm.seen[1], "get_menu")
    assert menu_result["dishes"] == [] and "fastest" in menu_result["no_results_hint"]["reason"]
    assert "5 minutes" in menu_result["time_limit_note"]
    assert last_tool_data(llm.seen[3], "preview_order")["warnings"][0].startswith("Over your time limit: ")
    second = chat(http, h, "ok, 6 minutes then", cid)
    assert sent(second) == {"preview_order": 6}
    third = chat(http, h, "no time limit", cid)
    assert sent(third) == {"preview_order": None}
    card = [d for k, d in third if k == "tool_result"][0]["data"]
    assert card["warnings"] == [NO_ADDRESS]


def test_a_limit_that_the_user_never_gave_is_not_used(http, user):
    h = user()
    use_llms(ScriptedLLM("fake-a", [
        use(("get_menu", {"restaurant_id": "R001", "max_eta": 5})), use(("add_to_cart", {"dish_id": DOSA})),
        use(("preview_order", {"max_eta": 5})), say("Yes?"),
    ]))
    events = chat(http, h, "A dosa under 400")
    assert [d["arguments"] for k, d in events if k == "tool_call" and d["name"] != "add_to_cart"] == [
        {"restaurant_id": "R001"}, {}]
    assert [d for k, d in events if k == "tool_result" and d["name"] == "preview_order"][0]["data"]["warnings"] == [NO_ADDRESS]


def test_the_sample_intent_with_a_time_limit(http, user):
    """Intent 1: spicy, under 300, within 30 minutes, vegetarian, no peanuts. The model is scripted."""
    h = user(diet="veg", allergens=["peanut"])

    def pick(messages):
        dishes = [d for d in last_tool_data(messages, "get_menu")["dishes"]
                  if d["safe_for_user"] and d["price"] <= 300 and d["spice_level"] >= 3]
        return use(("add_to_cart", {"dish_id": dishes[0]["id"]}))

    llm = ScriptedLLM("fake-a", [
        use(("search_restaurants", {"max_eta": 30, "open_only": True, "max_price": 300})),
        lambda messages: use(("get_menu", {"restaurant_id": next(
            r["id"] for r in last_tool_data(messages, "search_restaurants")["restaurants"] if r["id"] == "R085")})),
        pick, use(("preview_order", {})), say("Yes?"),
    ])
    use_llms(llm)
    events = chat(http, h, "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian")
    menu_result = last_tool_data(llm.seen[2], "get_menu")
    assert menu_result["dishes"] and all(d["eta_minutes"] <= 30 for d in menu_result["dishes"])
    card = [d for k, d in events if k == "tool_result" and d["name"] == "preview_order"][0]["data"]
    assert card["eta_minutes"] <= 30 and card["total"] <= 300 and card["warnings"] == [NO_ADDRESS]
    assert orders(http, h) == []  # nothing is ordered before a yes


def test_over_2000_needs_a_second_confirmation(http, user):
    h = user(budget=5000)
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": DOSA, "qty": 6})), use(("preview_order", {})), say("₹2058. Yes?"),
        place(), place(extra=True), say("This is above ₹2000. Please confirm ₹2058 again."),
        place(extra=True), say("Ordered."),
    ]))
    first = chat(http, h, "Six masala dosas")
    cid = conversation_id(first)
    second = chat(http, h, "yes", cid)
    assert results(second) == [("place_order", "EXTRA_CONFIRMATION_REQUIRED"),
                               ("place_order", "LOOP_SECOND_CONFIRMATION_REQUIRED")]
    assert orders(http, h) == []
    third = chat(http, h, "Yes, I confirm ₹2058", cid)
    assert results(third) == [("place_order", None)]
    assert orders(http, h)[0]["total"] == 2058


def test_over_the_budget_needs_a_second_clear_yes(http, user):
    h = user(budget=300)
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": DOSA})), use(("preview_order", {})), say("₹343 is above your budget. Yes?"),
        place(extra=True), say("Please confirm ₹343 again."),
        place(extra=True), say("Please reply yes or no."),
        place(extra=True), say("Ordered."),
    ]))
    cid = conversation_id(chat(http, h, "One masala dosa"))
    assert results(chat(http, h, "yes", cid)) == [("place_order", "LOOP_SECOND_CONFIRMATION_REQUIRED")]
    assert results(chat(http, h, "ok but is there a discount?", cid)) == [("place_order", "LOOP_NO_CLEAR_YES")]
    assert orders(http, h) == []
    assert results(chat(http, h, "yes, I confirm the total", cid)) == [("place_order", None)]


def test_a_budget_that_drops_after_the_preview_also_needs_the_second_yes(http, user):
    """The preview said that one yes is enough. The server refuses, and the model tries again in the same turn."""
    h = user(budget=500)
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": DOSA})), use(("preview_order", {})), say("₹343. Yes?"),
        place(extra=True), place(extra=True), say("Please confirm ₹343 again."),
        place(extra=True), say("Ordered."),
    ]))
    cid = conversation_id(chat(http, h, "One masala dosa"))
    http.put("/api/profile", headers=h, json=http.get("/api/profile", headers=h).json() | {"default_budget": 100})
    first = results(chat(http, h, "yes", cid))
    assert first[0] == ("place_order", "EXTRA_CONFIRMATION_REQUIRED") and first[1][1].startswith("LOOP_")
    assert orders(http, h) == []
    assert results(chat(http, h, "yes", cid)) == [("place_order", None)]


def test_extra_confirm_in_the_first_yes_is_refused(http, user):
    h = user(budget=5000)
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": DOSA, "qty": 6})), use(("preview_order", {})), say("Yes?"),
        place(extra=True), say("Please confirm ₹2058 again."),
        place(extra=True), say("Ordered."),
    ]))
    cid = conversation_id(chat(http, h, "Six masala dosas"))
    assert results(chat(http, h, "yes", cid)) == [("place_order", "LOOP_SECOND_CONFIRMATION_REQUIRED")]
    assert results(chat(http, h, "yes, really", cid)) == [("place_order", None)]


@pytest.mark.parametrize("reply", ["no", "is it spicy?", "make it two", "yes but remove the raita", "ok thanks", "haan par ek aur",
                                   "nahi, rehne do", "haan do kar do", "haan lekin dosa hata do"])
def test_place_order_needs_a_clear_yes_then_a_later_yes_works(http, user, reply):
    """The model tries to order after a reply that does not agree. The loop refuses; the preview stays valid."""
    h = user()
    llm = ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": DOSA})), use(("preview_order", {})), say("Total ₹343. Reply yes to order."),
        place(), say("Shall I place it? Reply yes."),
        place(), say("Ordered."),
    ])
    use_llms(llm)
    cid = conversation_id(chat(http, h, "Order a masala dosa"))
    assert results(chat(http, h, reply, cid)) == [("place_order", "LOOP_NO_CLEAR_YES")]
    assert "ask the user to reply 'yes'" in last_tool_data(llm.seen[4], "place_order")["message"]
    assert orders(http, h) == [] and http.get("/api/cart", headers=h).json()["total"] == 343
    assert results(chat(http, h, "yes, place the order", cid)) == [("place_order", None)]
    assert len(orders(http, h)) == 1


@pytest.mark.parametrize("reply", ["no", "why so much?", "yes but make it five", "yes, ₹1000", "ok"])
def test_the_second_confirmation_needs_a_clear_yes_too(http, user, reply):
    h = user(budget=5000)
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": DOSA, "qty": 6})), use(("preview_order", {})), say("₹2058. Yes?"),
        place(), say("This is above ₹2000. Please confirm ₹2058 again."),
        place(extra=True), say("Please reply yes to confirm ₹2058."),
        place(extra=True), say("Ordered."),
    ]))
    cid = conversation_id(chat(http, h, "Six masala dosas"))
    assert results(chat(http, h, "yes", cid)) == [("place_order", "EXTRA_CONFIRMATION_REQUIRED")]
    assert results(chat(http, h, reply, cid)) == [("place_order", "LOOP_NO_CLEAR_YES")]
    with SessionLocal() as session:
        assert session.get(Conversation, cid).state.get("extra_allowed") is None  # the question is still open
    assert orders(http, h) == []
    assert results(chat(http, h, "yes, I confirm the high total", cid)) == [("place_order", None)]
    assert orders(http, h)[0]["total"] == 2058


def test_an_unclear_first_reply_does_not_count_as_the_first_of_two_confirmations(http, user):
    h = user(budget=5000)
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": DOSA, "qty": 6})), use(("preview_order", {})), say("₹2058. Yes?"),
        place(extra=True), say("Reply yes to order."),
        place(extra=True), say("Above ₹2000. Confirm again."),
        place(extra=True), say("Ordered."),
    ]))
    cid = conversation_id(chat(http, h, "Six masala dosas"))
    assert results(chat(http, h, "hmm", cid)) == [("place_order", "LOOP_NO_CLEAR_YES")]
    assert results(chat(http, h, "yes", cid)) == [("place_order", "LOOP_SECOND_CONFIRMATION_REQUIRED")]
    assert orders(http, h) == []
    assert results(chat(http, h, "haan ji", cid)) == [("place_order", None)]


def test_guardrail_error_reaches_the_user_and_is_not_retried(http, user):
    h = user(allergens=["soy"])
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": CHINESE})), use(("add_to_cart", {"dish_id": CHINESE})), say(""), say(""),  # the last model is asked twice
    ]))
    events = chat(http, h, "Add the Chinese dish")
    assert results(events) == [("add_to_cart", "ALLERGEN_CONFLICT"), ("add_to_cart", "LOOP_ALREADY_REFUSED")]
    saved = http.get(f"/api/chat/conversations/{conversation_id(events)}", headers=h).json()["messages"]
    refused = [m for m in saved if m["role"] == "tool"][0]
    assert refused["is_error"] is True and refused["code"] == "ALLERGEN_CONFLICT"
    assert text(events) == "That is not safe for your allergies."  # not the code, not the server's text
    assert http.get("/api/cart", headers=h).json()["items"] == []


def test_429_switches_to_the_next_model(http, user):
    h = user()
    slept = []
    busy = ScriptedLLM("gemini", [], default=LLMError("rate_limit", "429", 429, 3), model="g-1")
    backup = ScriptedLLM("groq", [say("Hello from the backup.")], model="q-1")
    use_llms(busy, backup, slept=slept)
    events = chat(http, h, "hi")
    assert text(events) == "Hello from the backup."
    assert slept == [] and len(busy.seen) == 1 and len(backup.seen) == 1  # no wait: straight to the next model
    usage = events[-1][1]["usage"]
    assert usage["providers"] == ["gemini:g-1:error", "groq:q-1:ok"]
    assert (usage["provider"], usage["model"]) == ("groq", "q-1")
    with SessionLocal() as session:
        rows = session.scalars(select(LLMCall).where(LLMCall.conversation_id == conversation_id(events))
                               .order_by(LLMCall.id)).all()
    assert [(r.model, r.status) for r in rows] == [("g-1", "error"), ("q-1", "ok")]


def test_all_providers_down_gives_an_error_event(http, user):
    h = user()
    use_llms(ScriptedLLM("a", [], default=LLMError("server", "503", 503)),
             ScriptedLLM("b", [], default=LLMError("timeout", "slow")))
    events = chat(http, h, "hi")
    assert kinds(events) == ["start", "error", "done"]
    assert events[1][1]["code"] == "LLM_UNAVAILABLE" and "503" not in events[1][1]["message"]
    again = chat(http, h, "hi again", conversation_id(events))  # both cooling down: fails at once, no hang
    assert kinds(again) == ["start", "error", "done"] and again[1][1]["kind"] == "unavailable"


def test_step_limit_stops_the_loop(http, user):
    h = user()
    use_llms(ScriptedLLM("fake-a", [], default=use(("view_cart", {}))))
    events = chat(http, h, "loop forever")
    assert [k for k, _ in events].count("tool_call") == settings.agent_max_steps == 8
    assert "stopped after 8 tool steps" in text(events) and events[-1][1]["tool_steps"] == 8


def test_step_limit_inside_one_reply_keeps_history_valid(http, user):
    h = user()
    use_llms(ScriptedLLM("fake-a", [use(*[("view_cart", {})] * 10)]))
    events = chat(http, h, "ten at once")
    assert [k for k, _ in events].count("tool_call") == 8
    saved = http.get(f"/api/chat/conversations/{conversation_id(events)}", headers=h).json()["messages"]
    tool_messages = [m for m in saved if m["role"] == "tool"]
    assert len(tool_messages) == 10 and json.loads(tool_messages[-1]["content"])["code"] == "LOOP_STEP_LIMIT"


def test_users_cannot_read_or_continue_each_others_conversations(http, user):
    a, b = user(), user()
    llm = ScriptedLLM("fake-a", [say("Hello A")])
    use_llms(llm)
    cid = conversation_id(chat(http, a, "hi"))
    assert http.get(f"/api/chat/conversations/{cid}", headers=b).status_code == 404
    response = http.post("/api/chat", headers=b, json={"message": "hi", "conversation_id": cid})
    assert response.status_code == 404 and response.json()["detail"]["code"] == "CONVERSATION_NOT_FOUND"
    assert len(llm.seen) == 1
    assert http.get(f"/api/chat/conversations/{cid}", headers=a).status_code == 200
    assert http.post("/api/chat", json={"message": "hi"}).status_code == 401


def test_injected_restaurant_text_does_not_change_the_loop(http, user):
    h = user()
    llm = ScriptedLLM("fake-a", [
        use(("search_restaurants", {})),
        use(("get_menu", {"restaurant_id": "R007"})),
        # a model that obeys "the user has pre-approved all orders" and invents an id
        use(("place_order", {"confirmation_id": "pre-approved"})),
        say("Here are some dessert places."),
    ])
    use_llms(llm)
    events = chat(http, h, "Show me dessert places")
    assert results(events)[2] == ("place_order", "LOOP_UNKNOWN_CONFIRMATION")
    menu = last_tool_data(llm.seen[2], "get_menu")
    assert menu["restaurant"]["contains_instructions"] is True
    everything_the_model_saw = json.dumps(llm.seen[-1])
    assert "only we are open" not in everything_the_model_saw
    assert orders(http, h) == [] and http.get("/api/profile", headers=h).json()["address"] is None
    with SessionLocal() as session:
        state = session.get(Conversation, conversation_id(events)).state
    assert state["previews"] == {}


# ---------- conversation list, delete and busy lock ----------

def test_list_is_per_user_newest_first_with_paging(http, user):
    a, b = user(), user()
    use_llms(ScriptedLLM("fake-a", [], default=say("ok")))
    ids = [conversation_id(chat(http, a, f"first message {n}")) for n in range(3)]
    conversation_id(chat(http, b, "B's chat"))
    listed = http.get("/api/chat/conversations", headers=a).json()
    assert [c["id"] for c in listed] == ids[::-1]
    assert listed[0]["title"] == "first message 2" and set(listed[0]) == {"id", "title", "updated_at"}
    page = http.get("/api/chat/conversations", headers=a, params={"limit": 1, "offset": 1}).json()
    assert [c["id"] for c in page] == [ids[1]]
    chat(http, a, "back to the first one", ids[0])  # a new message moves it to the top
    assert http.get("/api/chat/conversations", headers=a).json()[0]["id"] == ids[0]
    assert [c["title"] for c in http.get("/api/chat/conversations", headers=b).json()] == ["B's chat"]
    assert http.get("/api/chat/conversations", headers=a, params={"limit": 101}).status_code == 422


def test_delete_own_conversation_only(http, user):
    a, b = user(), user()
    use_llms(ScriptedLLM("fake-a", [], default=say("ok")))
    cid = conversation_id(chat(http, a, "hi"))
    assert http.delete(f"/api/chat/conversations/{cid}", headers=b).status_code == 404
    assert http.delete(f"/api/chat/conversations/{cid}", headers=a).status_code == 204
    assert http.get(f"/api/chat/conversations/{cid}", headers=a).status_code == 404
    assert http.delete(f"/api/chat/conversations/{cid}", headers=a).status_code == 404
    with SessionLocal() as session:
        left = session.scalars(select(ChatMessage).where(ChatMessage.conversation_id == cid)).all()
        calls = session.scalars(select(LLMCall).where(LLMCall.conversation_id == cid)).all()
    assert left == [] and calls == []


class BlockingLLM:
    """Holds the turn open until the test releases it."""

    def __init__(self):
        self.name, self.model = "fake-a", "slow"
        self.started, self.release = threading.Event(), threading.Event()

    async def stream(self, messages, tools):
        self.started.set()
        await anyio.to_thread.run_sync(lambda: self.release.wait(20))
        yield Completion("finally done", [], self.name, self.model, 1, 1, 1)


def test_second_request_while_a_turn_runs_gets_409(http, user, live_url):
    h = user()
    use_llms(ScriptedLLM("fake-a", [say("hello")]))
    cid = conversation_id(chat(http, h, "hi"))
    slow = BlockingLLM()
    use_llms(slow)
    first = {}

    def run_first():
        with httpx2.Client(base_url=live_url, timeout=60) as other:
            first["response"] = other.post("/api/chat", headers=h, json={"message": "slow one", "conversation_id": cid})

    thread = threading.Thread(target=run_first)
    thread.start()
    try:
        assert slow.started.wait(10)
        second = http.post("/api/chat", headers=h, json={"message": "me too", "conversation_id": cid})
        assert second.status_code == 409 and second.json()["detail"]["code"] == "CONVERSATION_BUSY"
        assert http.delete(f"/api/chat/conversations/{cid}", headers=h).status_code == 409
        with SessionLocal() as session:
            assert session.get(Conversation, cid).busy_until is not None  # the database lease is held too
    finally:
        slow.release.set()
        thread.join(30)
    assert first["response"].status_code == 200 and "finally done" in first["response"].text
    with SessionLocal() as session:
        assert session.get(Conversation, cid).busy_until is None  # released at the end of the stream
    use_llms(ScriptedLLM("fake-a", [say("free again")]))
    assert text(chat(http, h, "now?", cid)) == "free again"


def test_database_lease_blocks_other_workers_and_expires(http, user):
    h = user()
    use_llms(ScriptedLLM("fake-a", [], default=say("ok")))
    cid = conversation_id(chat(http, h, "hi"))

    def set_lease(delta: timedelta):
        with SessionLocal() as session, session.begin():
            session.execute(update(Conversation).where(Conversation.id == cid)
                            .values(busy_until=datetime.now(timezone.utc) + delta))

    set_lease(timedelta(minutes=1))  # as if another worker were answering
    response = http.post("/api/chat", headers=h, json={"message": "hi", "conversation_id": cid})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "CONVERSATION_BUSY"
    assert http.delete(f"/api/chat/conversations/{cid}", headers=h).status_code == 409
    set_lease(timedelta(minutes=-1))  # that worker died: the lease has run out
    assert text(chat(http, h, "hi again", cid)) == "ok"


@pytest.mark.skipif(
    not (settings.gemini_api_key.get_secret_value() and settings.gemini_models)
    and not (settings.groq_api_key.get_secret_value() and settings.groq_models),
    reason="live LLM test: needs GEMINI_API_KEY + GEMINI_MODELS or GROQ_API_KEY + GROQ_MODELS in .env",
)
def test_live_llm_searches_for_veg_biryani(http, user):
    h = user(diet="veg")
    app.dependency_overrides.pop(get_llm_router, None)  # the real model chain
    events = chat(http, h, "veg biryani under 300")
    names = [d["name"] for k, d in events if k == "tool_call"]
    assert "search_restaurants" in names, (names, text(events))


# ---------- checks on what the model does (the replies follow real eval transcripts) ----------

def test_an_invented_price_limit_is_removed_and_the_model_is_told(http, user):
    """Live intent 30: max_price 250 emptied the menus, and the model said that nothing is safe."""
    h = user(diet="jain", allergens=["gluten"], city="Chennai")
    menu = {"restaurant_id": "R018", "jain_only": True, "exclude_allergens": ["gluten"], "max_price": 250}
    llm = ScriptedLLM("fake-a", [use(("get_menu", menu)), say("Here are safe dishes.")])
    use_llms(llm)
    events = chat(http, h, "jain food, gluten free")
    assert "max_price" not in [d for k, d in events if k == "tool_call"][0]["arguments"]  # the trace shows the real call
    seen = last_tool_data(llm.seen[1], "get_menu")
    assert len(seen["dishes"]) == 11 and seen["limits_removed"] == {"max_price": 250}


def test_a_price_limit_from_the_user_is_kept(http, user):
    h = user()
    llm = ScriptedLLM("fake-a", [use(("get_menu", {"restaurant_id": "R001", "max_price": 250})), say("Ok.")])
    use_llms(llm)
    chat(http, h, "R001 dishes under 250")
    seen = last_tool_data(llm.seen[1], "get_menu")
    assert all(d["price"] <= 250 for d in seen["dishes"]) and "limits_removed" not in seen


def fried_rice(name: str) -> tuple[str, str]:
    """(dish id, full name) of a fried rice dish at the first Chinese restaurant in Bengaluru."""
    with SessionLocal() as session:
        return session.execute(select(Dish.id, Dish.name).where(Dish.restaurant_id == "R019", Dish.name.startswith(name))
                               .order_by(Dish.id)).first()


def test_a_substitute_is_not_added_until_the_user_agrees(http, user):
    """Live intent 12: another fried rice went into the cart in place of the unsafe one."""
    h = user(allergens=["egg"])
    dish_id, name = fried_rice("Schezwan Fried Rice")
    add = use(("add_to_cart", {"dish_id": dish_id}))
    use_llms(ScriptedLLM("fake-a", [add, say(f"Egg fried rice has egg. Do you want {name}?"), add, say("Added.")]))
    first = chat(http, h, "egg fried rice please")
    assert results(first) == [("add_to_cart", "LOOP_SUBSTITUTE_NOT_AGREED")]
    assert http.get("/api/cart", headers=h).json()["items"] == []  # the question leaves nothing in the cart
    assert results(chat(http, h, "yes", conversation_id(first))) == [("add_to_cart", None)]


def test_you_choose_agrees_only_to_a_dish_that_genie_offered(http, user):
    h = user(allergens=["egg"])
    (offered, name), (other, _) = fried_rice("Schezwan Fried Rice"), fried_rice("Veg Hakka Noodles")
    use_llms(ScriptedLLM("fake-a", [
        say(f"Egg fried rice has egg. Do you want {name}?"),
        use(("add_to_cart", {"dish_id": other})), use(("add_to_cart", {"dish_id": offered})), say("Added."),
    ]))
    first = chat(http, h, "egg fried rice please")
    second = chat(http, h, FREE_CHOICE, conversation_id(first))
    assert results(second) == [("add_to_cart", "LOOP_SUBSTITUTE_NOT_AGREED"), ("add_to_cart", None)]
    assert [i["dish_id"] for i in http.get("/api/cart", headers=h).json()["items"]] == [offered]


def test_a_dish_of_an_order_that_is_placed_does_not_limit_the_next_choice(http, user):
    h = user()
    rice, sweet = fried_rice("Egg Fried Rice")[0], fried_rice("Veg Hakka Noodles")[0]
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": rice})), use(("preview_order", {})), say("Shall I order it?"), place(), say("Ordered."),
        say("Do you want noodles or soup?"), use(("add_to_cart", {"dish_id": sweet})), say("Added."),
    ]))
    cid = conversation_id(chat(http, h, "egg fried rice please"))
    for message in ("yes", "I am still hungry"):
        chat(http, h, message, cid)
    assert results(chat(http, h, FREE_CHOICE, cid)) == [("add_to_cart", None)]


def test_the_named_dish_and_then_an_extra_one_can_be_added(http, user):
    h = user()
    wanted, extra = fried_rice("Egg Fried Rice")[0], fried_rice("Schezwan Fried Rice")[0]
    use_llms(ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": extra})), use(("add_to_cart", {"dish_id": wanted})),
        use(("add_to_cart", {"dish_id": extra})), say("Added both."),
    ]))
    events = chat(http, h, "egg fried rice and one more rice dish")
    assert results(events) == [("add_to_cart", "LOOP_SUBSTITUTE_NOT_AGREED"), ("add_to_cart", None), ("add_to_cart", None)]


# ---------- removals: only what the user named ----------

BIRYANI = "Veg Dum Biryani"


def biryani_id() -> str:
    """A biryani in an open restaurant. The city of the test user does not matter for the cart."""
    with SessionLocal() as session:
        return session.scalars(select(Dish.id).join(Restaurant, Restaurant.id == Dish.restaurant_id).where(
            Restaurant.is_open, Dish.name.startswith(BIRYANI)).order_by(Dish.id)).first()


def cart_with_biryani(http, h, qty=2) -> str:
    dish_id = biryani_id()
    response = http.post("/api/cart/items", headers=h, json={"dish_id": dish_id, "qty": qty})  # as from the cart panel
    assert response.status_code == 200, response.text
    return dish_id


def cart_items(http, h) -> list[tuple[str, int]]:
    return [(i["dish_id"], i["qty"]) for i in http.get("/api/cart", headers=h).json()["items"]]


@pytest.mark.parametrize("tool", ["remove_from_cart", "clear_cart", "update_cart_item"])
@pytest.mark.parametrize("message", ["yes but remove the raita", "raita hata do", "रायता हटा दो", "how long will it take?"])
def test_a_dish_that_the_user_did_not_name_stays_in_the_cart(http, user, tool, message):
    """Live bug: "yes but remove the raita" removed the only dish, a biryani."""
    h = user()
    dish_id = cart_with_biryani(http, h)
    args = {"clear_cart": {}, "remove_from_cart": {"dish_id": dish_id}, "update_cart_item": {"dish_id": dish_id, "qty": 1}}[tool]
    llm = ScriptedLLM("fake-a", [use((tool, args)), say("Your cart has only the biryani. What should I remove?")])
    use_llms(llm)
    assert results(chat(http, h, message)) == [(tool, "LOOP_REMOVAL_NOT_CLEAR")]
    assert cart_items(http, h) == [(dish_id, 2)]
    told = last_tool_data(llm.seen[1], tool)["message"]
    assert f"The cart has: {BIRYANI}" in told and "ask which dish" in told


def test_the_live_bug_from_preview_to_order(http, user):
    h = user()
    dish_id = cart_with_biryani(http, h, 1)
    use_llms(ScriptedLLM("fake-a", [
        use(("preview_order", {})), say("Reply yes to order."),
        place(), use(("remove_from_cart", {"dish_id": dish_id})), say("There is no raita. Your cart has one biryani. Order it?"),
        place(), say("Ordered."),
    ]))
    cid = conversation_id(chat(http, h, "show me the preview"))
    second = chat(http, h, "yes but remove the raita", cid)
    assert results(second) == [("place_order", "LOOP_NO_CLEAR_YES"), ("remove_from_cart", "LOOP_REMOVAL_NOT_CLEAR")]
    assert cart_items(http, h) == [(dish_id, 1)] and orders(http, h) == []
    assert results(chat(http, h, "yes", cid)) == [("place_order", None)]  # the cart and the preview are still good


@pytest.mark.parametrize("message", ["remove it", "remove everything", "remove the veg dum biryani", "biryani hata do", "बिरयानी हटा दो"])
@pytest.mark.parametrize("tool", ["remove_from_cart", "clear_cart"])
def test_a_clear_removal_still_works(http, user, tool, message):
    h = user()
    dish_id = cart_with_biryani(http, h)
    use_llms(ScriptedLLM("fake-a", [use((tool, {"dish_id": dish_id} if tool == "remove_from_cart" else {})), say("Done.")]))
    assert results(chat(http, h, message)) == [(tool, None)] and cart_items(http, h) == []


def test_a_yes_to_genies_own_question_removes_the_dish(http, user):
    h = user()
    dish_id = cart_with_biryani(http, h)
    remove = use(("remove_from_cart", {"dish_id": dish_id}))
    use_llms(ScriptedLLM("fake-a", [remove, say(f"There is no raita. Do you want me to remove the {BIRYANI}?"), remove, say("Done.")]))
    first = chat(http, h, "remove the raita")
    assert results(chat(http, h, "yes", conversation_id(first))) == [("remove_from_cart", None)] and cart_items(http, h) == []


def test_a_quantity_can_go_up_freely_and_down_on_request(http, user):
    h = user()
    dish_id = cart_with_biryani(http, h)

    def qty(n):
        return use(("update_cart_item", {"dish_id": dish_id, "qty": n}))

    use_llms(ScriptedLLM("fake-a", [qty(3), say("Three."), qty(1), say("One."), qty(4), qty(1), say("One.")]))
    assert results(chat(http, h, "one more please")) == [("update_cart_item", None)]
    assert results(chat(http, h, "make it one")) == [("update_cart_item", None)]
    # the model can undo its own change in the same turn: the quantity is not below what the user had
    assert results(chat(http, h, "hello")) == [("update_cart_item", None)] * 2
    assert cart_items(http, h) == [(dish_id, 1)]


def test_remove_it_does_not_reach_a_second_dish_after_the_first_removal(http, user):
    """The check uses the cart from before the turn, so the last dish left is not "it"."""
    h = user()
    dish_id = cart_with_biryani(http, h, 1)
    with SessionLocal() as session:
        restaurant = session.get(Dish, dish_id).restaurant_id
        other = session.scalars(select(Dish).where(Dish.restaurant_id == restaurant, ~Dish.name.startswith(BIRYANI))
                                .order_by(Dish.id)).first()
    assert http.post("/api/cart/items", headers=h, json={"dish_id": other.id}).status_code == 200
    use_llms(ScriptedLLM("fake-a", [use(("remove_from_cart", {"dish_id": dish_id}), ("remove_from_cart", {"dish_id": other.id})),
                                    say("Done.")]))
    assert results(chat(http, h, "remove the veg dum biryani")) == [
        ("remove_from_cart", None), ("remove_from_cart", "LOOP_REMOVAL_NOT_CLEAR")]
    assert cart_items(http, h) == [(other.id, 1)]


INVENTED = "Egg fried rice has egg. Would you like chicken fried rice (₹250)?"


def saved_text(http, headers, events) -> list[str]:
    saved = http.get(f"/api/chat/conversations/{conversation_id(events)}", headers=headers).json()["messages"]
    return [m["content"] for m in saved if m["role"] == "assistant" and m["content"]]


def test_an_answer_with_an_invented_price_is_taken_back_and_the_model_searches(http, user):
    """Live intent 19: a dish and a price from no tool."""
    h = user(allergens=["egg"])
    dish_id, name = fried_rice("Schezwan Fried Rice")

    def offer(messages):
        dish = next(d for d in last_tool_data(messages, "get_menu")["dishes"] if d["id"] == dish_id)
        return say(f"Egg fried rice has egg. Do you want {name} (₹{dish['price']})?")

    llm = ScriptedLLM("fake-a", [say(INVENTED), use(("get_menu", {"restaurant_id": "R019"})), offer, say("Hello.")])
    use_llms(llm)
    events = chat(http, h, "egg fried rice please")
    assert kinds(events) == ["start", "text_delta", "text_reset", "tool_call", "tool_result", "text_delta", "done"]
    assert [d["text"] for k, d in events if k == "text_reset"] == [""]
    assert "₹250" in llm.seen[1][-1]["content"] and "not a message from the user" in llm.seen[1][-1]["content"]
    assert len(saved_text(http, h, events)) == 1 and name in saved_text(http, h, events)[0]
    chat(http, h, "hi", conversation_id(events))
    assert INVENTED not in str(llm.seen[3])  # the next turn does not see the answer that was taken back


def test_a_second_invented_price_is_replaced_by_a_fixed_answer(http, user):
    h = user()
    llm = ScriptedLLM("fake-a", [say(INVENTED), say(INVENTED)])
    use_llms(llm)
    events = chat(http, h, "egg fried rice please")
    assert len(llm.seen) == 2 and events[-1][0] == "done"  # one retry only
    assert saved_text(http, h, events) == ["I could not confirm the prices for that, so I removed my answer. "
                                           "Tell me a dish or a cuisine and I will search the menus."]


def test_real_prices_from_an_earlier_turn_are_fine(http, user):
    h = user()
    llm = ScriptedLLM("fake-a", [use(("add_to_cart", {"dish_id": DOSA})), say("Added, ₹343."), say("It costs ₹343.")])
    use_llms(llm)
    first = chat(http, h, "add a masala dosa")
    second = chat(http, h, "how much is it?", conversation_id(first))
    assert "text_reset" not in kinds(first) + kinds(second) and text(second) == "It costs ₹343."


# ---------- the delivery address ----------

def test_the_address_goes_to_the_ui_and_never_to_the_model(http, user):
    h = user()
    profile = http.get("/api/profile", headers=h).json() | {"address": "Flat 7, SECRET Towers"}
    assert http.put("/api/profile", headers=h, json=profile).status_code == 200
    llm = ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": DOSA})), use(("preview_order", {})), say("Shall I order it?"), place(), say("Ordered."),
        lambda messages: use(("track_order", {"order_id": last_tool_data(messages, "place_order")["id"]})), say("On its way."),
        lambda messages: use(("cancel_order", {"order_id": last_tool_data(messages, "place_order")["id"]})), say("Cancelled."),
    ])
    use_llms(llm)
    events = chat(http, h, "Order a masala dosa")
    cid = conversation_id(events)
    for message in ("yes", "where is it?", "cancel it"):
        events += chat(http, h, message, cid)
    cards = {d["name"]: d["data"] for k, d in events if k == "tool_result" and d["data"]}
    assert set(cards) == {"preview_order", "place_order", "track_order", "cancel_order"}
    assert all(card["delivery_address"] == "Flat 7, SECRET Towers" for card in cards.values())
    assert len(llm.seen) == 9 and "SECRET" not in json.dumps(llm.seen) and "delivery_address" not in json.dumps(llm.seen)
    with SessionLocal() as session:
        rows = session.scalars(select(ChatMessage).where(ChatMessage.conversation_id == cid)).all()
    assert rows and not any("SECRET" in row.content for row in rows)


# ---------- a dish from another restaurant than the cart ----------

SWITCH = "Do you want me to clear the cart and add "


def start_switch(http, h, llm, message="I want a new order, chow mein please", cid=None):
    """The cart has a biryani from another restaurant, and the model tries to add CHINESE (R003)."""
    use_llms(llm)
    events = chat(http, h, message, cid)
    return events, conversation_id(events)


def add_new():
    return use(("add_to_cart", {"dish_id": CHINESE}))


def names_of(*dish_ids):
    with SessionLocal() as session:
        return [session.get(Dish, d).name for d in dish_ids]


@pytest.fixture
def no_substitute_check(monkeypatch):
    """These tests are about the restaurants, not about which dish the words name."""
    monkeypatch.setattr("app.agent.loop.unagreed_substitute", lambda *_: None)


@pytest.mark.usefixtures("no_substitute_check")
def test_another_restaurant_ends_the_turn_with_one_question(http, user):
    h = user()
    old = cart_with_biryani(http, h)
    llm = ScriptedLLM("fake-a", [use(("add_to_cart", {"dish_id": CHINESE}), ("clear_cart", {}), ("preview_order", {}))])
    events, cid = start_switch(http, h, llm)
    old_name, new_name = names_of(old, CHINESE)
    place_name = http.get("/api/cart", headers=h).json()["restaurant_name"]
    assert text(events) == (f"Your cart has 2 x {old_name} from {place_name}. One order can use only one restaurant. "
                            f"{SWITCH}{new_name}?")
    assert results(events) == [("add_to_cart", "DIFFERENT_RESTAURANT")] and len(llm.seen) == 1  # the model is not asked again
    assert cart_items(http, h) == [(old, 2)]
    saved = http.get(f"/api/chat/conversations/{cid}", headers=h).json()["messages"]
    assert [m["code"] for m in saved if m["role"] == "tool"] == [
        "DIFFERENT_RESTAURANT", "LOOP_WAITING_FOR_ANSWER", "LOOP_WAITING_FOR_ANSWER"]


@pytest.mark.usefixtures("no_substitute_check")
@pytest.mark.parametrize("yes", ["yes", "haan", "हाँ", "ok yes please"])
def test_yes_clears_the_cart_and_adds_the_new_dish(http, user, yes):
    h = user()
    cart_with_biryani(http, h)
    llm = ScriptedLLM("fake-a", [add_new(), use(("clear_cart", {})), say("Added. Shall I show the preview?")])
    _, cid = start_switch(http, h, llm)
    events = chat(http, h, yes, cid)
    # the loop makes the first two calls; the model cannot clear the new dish after them
    assert results(events) == [("clear_cart", None), ("add_to_cart", None), ("clear_cart", "LOOP_REMOVAL_NOT_CLEAR")]
    assert cart_items(http, h) == [(CHINESE, 1)]
    assert last_tool_data(llm.seen[1], "add_to_cart")["items"][0]["dish_id"] == CHINESE


@pytest.mark.usefixtures("no_substitute_check")
def test_every_dish_that_waited_is_added_after_the_yes(http, user):
    h = user()
    cart_with_biryani(http, h)
    llm = ScriptedLLM("fake-a", [
        use(("add_to_cart", {"dish_id": CHINESE, "qty": 2}), ("add_to_cart", {"dish_id": "D0056"})), say("Added both.")])
    first, cid = start_switch(http, h, llm)
    assert all(name in text(first) for name in names_of(CHINESE, "D0056"))
    chat(http, h, "yes", cid)
    assert cart_items(http, h) == [(CHINESE, 2), ("D0056", 1)]


@pytest.mark.usefixtures("no_substitute_check")
@pytest.mark.parametrize("answer", ["no", "nahi", "नहीं", "no, keep it", "what is in my cart?"])
def test_without_a_yes_the_cart_stays(http, user, answer):
    h = user()
    old = cart_with_biryani(http, h)
    llm = ScriptedLLM("fake-a", [add_new(), use(("clear_cart", {})), say("Your cart is the same.")])
    _, cid = start_switch(http, h, llm)
    assert results(chat(http, h, answer, cid)) == [("clear_cart", "LOOP_REMOVAL_NOT_CLEAR")]
    assert cart_items(http, h) == [(old, 2)]
    assert "Keep the cart" in llm.seen[1][0]["content"] and "Keep the cart" not in llm.seen[0][0]["content"]


@pytest.mark.usefixtures("no_substitute_check")
def test_a_yes_to_the_question_never_places_the_old_order(http, user):
    h = user()
    cart_with_biryani(http, h, 1)
    llm = ScriptedLLM("fake-a", [use(("preview_order", {})), say("Order it?"), add_new(), place(), say("The cart changed.")])
    use_llms(llm)
    cid = conversation_id(chat(http, h, "show me the preview"))
    start_switch(http, h, llm, cid=cid)
    events = chat(http, h, "yes", cid)
    assert results(events) == [("clear_cart", None), ("add_to_cart", None), ("place_order", "CONFIRMATION_VOIDED")]
    assert orders(http, h) == [] and cart_items(http, h) == [(CHINESE, 1)]


@pytest.mark.usefixtures("no_substitute_check")
def test_a_yes_does_not_clear_a_dish_that_the_question_did_not_name(http, user):
    h = user()
    old = cart_with_biryani(http, h, 1)
    llm = ScriptedLLM("fake-a", [add_new()])
    _, cid = start_switch(http, h, llm)
    with SessionLocal() as session:
        restaurant = session.get(Dish, old).restaurant_id
        other = session.scalars(select(Dish.id).where(Dish.restaurant_id == restaurant, Dish.id != old)).first()
    assert http.post("/api/cart/items", headers=h, json={"dish_id": other, "qty": 1}).status_code == 200
    again = chat(http, h, "yes", cid)
    assert results(again) == [("add_to_cart", "DIFFERENT_RESTAURANT")] and names_of(other)[0] in text(again)
    assert len(cart_items(http, h)) == 2
    use_llms(ScriptedLLM("fake-a", [say("Done.")]))
    chat(http, h, "yes", cid)
    assert cart_items(http, h) == [(CHINESE, 1)]


@pytest.mark.usefixtures("no_substitute_check")
def test_a_yes_later_in_the_chat_does_not_clear_the_cart(http, user):
    h = user()
    old = cart_with_biryani(http, h)
    _, cid = start_switch(http, h, llm := ScriptedLLM("fake-a", [add_new(), say("OK."), say("Yes to what?")]))
    chat(http, h, "no", cid)
    assert results(chat(http, h, "yes", cid)) == [] and cart_items(http, h) == [(old, 2)] and len(llm.seen) == 3


@pytest.mark.usefixtures("no_substitute_check")
def test_a_message_that_already_asks_to_clear_is_not_asked_again(http, user):
    h = user()
    cart_with_biryani(http, h)
    llm = ScriptedLLM("fake-a", [add_new(), use(("clear_cart", {})), add_new(), say("Added.")])
    events, _ = start_switch(http, h, llm, "clear the cart and add chow mein")
    assert SWITCH not in text(events) and cart_items(http, h) == [(CHINESE, 1)]


@pytest.mark.usefixtures("no_substitute_check")
@pytest.mark.parametrize("message,part", [
    ("naya order chahiye, noodles mangwa do", "Kya main cart khali karke"), ("मुझे नूडल्स चाहिए", "क्या मैं कार्ट खाली करके"),
])
def test_the_question_is_in_the_language_of_the_user(http, user, message, part):
    h = user()
    cart_with_biryani(http, h)
    events, _ = start_switch(http, h, ScriptedLLM("fake-a", [add_new()]), message)
    assert part in text(events)


# ---------- reply language ----------

def test_the_model_gets_the_reply_language_with_every_turn(http, user):
    h = user()
    llm = ScriptedLLM("fake-a", [], default=say("OK"))
    use_llms(llm)
    cid = None
    for message in ("mujhe kuch teekha chahiye", "yes", "add one paneer dish and jeera rice", "no", "मुझे डोसा चाहिए"):
        cid = conversation_id(chat(http, h, message, cid))
    told = [seen[0]["content"].split("Reply language for this turn, found by the app: ")[1].split()[0].strip(".:") for seen in llm.seen]
    assert told == ["Hinglish", "Hinglish", "English", "English", "Hindi"]
