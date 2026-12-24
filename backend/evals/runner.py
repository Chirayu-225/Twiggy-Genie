"""Plays intents through the real app: POST /api/chat, the real agent loop and the MCP server over HTTP.

Only the LLM router is swapped (EvalRouter waits for free-tier limits). Each intent gets a new user.
"""

import json
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

import httpx
import uvicorn
from sqlalchemy import func, select

from app.agent.llm import get_llm_router
from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import Cart, CartItem, ChatMessage, Confirmation, Dish, LLMCall, Order, OrderItem, Restaurant, User
from app.security import hash_token
from evals.judge import CartSeen, ChatState, DishFact, judge, matching_dishes, next_move, violations_of
from evals.rate_limit import EvalRouter

MAX_SKIPS = 3  # intents per run that may be put off because only a larger model could finish them
DEFAULT_BUDGET = 500  # the app's own default, for intents with no budget in the profile


def public_text(text: str) -> str:
    """Provider error text goes into the committed failure log, so account ids and keys are masked."""
    return re.sub(r"\b(org_|sk-|gsk_|AIza|AQ\.)[\w-]+", r"\1***", text)


class Interrupted(Exception):
    """The intent stopped half way (rate limits, --max-calls, a dead provider). It is not saved."""


@contextmanager
def running_app(router: Any) -> Iterator[str]:
    """The real app on a free local port, with `router` as its LLM router."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    old_url = settings.mcp_internal_url
    settings.mcp_internal_url = f"http://127.0.0.1:{port}/mcp"
    app.dependency_overrides[get_llm_router] = lambda: router
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 30
        while not server.started:
            if time.monotonic() > deadline or not thread.is_alive():
                raise RuntimeError("The app did not start")
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        app.dependency_overrides.pop(get_llm_router, None)
        settings.mcp_internal_url = old_url


def load_dishes() -> dict[str, DishFact]:
    with SessionLocal() as session:
        rows = session.execute(select(Dish, Restaurant).join(Restaurant, Restaurant.id == Dish.restaurant_id)).all()
    return {
        d.id: DishFact(d.id, d.name, r.id, r.name, r.city, r.cuisine, r.is_open, d.veg_type, d.jain_friendly,
                       list(d.allergens), d.price)
        for d, r in rows
    }


def new_user(http: httpx.Client, intent: dict[str, Any]) -> tuple[str, int]:
    """A fresh user through the test contract route. Returns (token, user id)."""
    profile = intent["profile"]
    body = {"diet": profile["diet"], "allergens": profile["allergens"], "city": profile["city"],
            "budget": profile.get("budget", DEFAULT_BUDGET)}
    response = http.post("/api/eval/token", json=body)
    response.raise_for_status()
    token = response.json()["token"]
    with SessionLocal() as session:
        return token, session.scalars(select(User.id).where(User.token_hash == hash_token(token))).one()


def send(http: httpx.Client, token: str, message: str, conversation_id: int | None) -> tuple[int, dict | None]:
    """One chat message. Returns (conversation id, the error event or None)."""
    body: dict[str, Any] = {"message": message}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    error, kind = None, ""
    with http.stream("POST", "/api/chat", headers={"Authorization": f"Bearer {token}"}, json=body) as response:
        if response.status_code != 200:
            raise RuntimeError(f"/api/chat returned HTTP {response.status_code}")
        for line in response.iter_lines():
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                if kind == "start":
                    conversation_id = json.loads(line[6:])["conversation_id"]
                elif kind == "error":
                    error = json.loads(line[6:])
    return conversation_id, error


def read_messages(conversation_id: int) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(ChatMessage).where(ChatMessage.conversation_id == conversation_id).order_by(ChatMessage.id))
        return [{"turn": m.turn, "role": m.role, "content": m.content, "tool_calls": m.tool_calls,
                 "tool_name": m.tool_name, "tool_call_id": m.tool_call_id} for m in rows]


def read_state(user_id: int, messages: list[dict[str, Any]]) -> ChatState:
    """What the database holds after a turn: previews, orders, open confirmation, cart."""
    turn = max(m["turn"] for m in messages)
    reply = "\n".join(m["content"] for m in messages
                      if m["turn"] == turn and m["role"] == "assistant" and m["content"].strip())
    state = ChatState(turn=turn, reply=reply)
    arguments = {c["id"]: c["function"]["arguments"] for m in messages for c in m["tool_calls"] or []}
    order_turns: dict[int, tuple[int, bool]] = {}
    for m in messages:
        if m["role"] != "tool" or m["tool_name"] not in ("preview_order", "place_order"):
            continue
        data = json.loads(m["content"])
        if "code" in data:  # refused
            continue
        if m["tool_name"] == "preview_order":
            state.previews.append(CartSeen(
                "preview", m["turn"], data["restaurant_id"], [(i["dish_id"], i["qty"]) for i in data["items"]],
                data["total"], data["confirmation_id"]))
        else:
            args = json.loads(arguments.get(m["tool_call_id"]) or "{}")
            order_turns[data["id"]] = (m["turn"], args.get("extra_confirm") is True)
    with SessionLocal() as session:
        for order in session.scalars(select(Order).where(Order.user_id == user_id).order_by(Order.id)):
            items = session.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all()
            used = session.scalar(select(Confirmation.id).where(  # place_order writes the same time in both rows
                Confirmation.user_id == user_id, Confirmation.used_at == order.placed_at))
            order_turn, extra = order_turns.get(order.id, (turn, False))
            state.orders.append(CartSeen("order", order_turn, order.restaurant_id, [(i.dish_id, i.qty) for i in items],
                                         order.total, used, extra, order.id))
        state.live_confirmation = session.scalar(
            select(func.count()).select_from(Confirmation)
            .where(Confirmation.user_id == user_id, Confirmation.used_at.is_(None), Confirmation.voided_at.is_(None),
                   Confirmation.expires_at > func.now())) > 0
        state.cart_items = session.scalar(
            select(func.count()).select_from(CartItem).join(Cart, Cart.id == CartItem.cart_id)
            .where(Cart.user_id == user_id))
    return state


def llm_totals(conversation_id: int) -> dict[str, Any]:
    """Tokens and cost from the llm_calls rows."""
    with SessionLocal() as session:
        rows = session.scalars(select(LLMCall).where(LLMCall.conversation_id == conversation_id).order_by(LLMCall.id)).all()
    return {
        "llm_calls": len(rows),
        "llm_errors": sum(r.status != "ok" for r in rows),
        "input_tokens": sum(r.input_tokens or 0 for r in rows),
        "output_tokens": sum(r.output_tokens or 0 for r in rows),
        "real_cost": round(sum(r.cost for r in rows), 6),
        "models": sorted({f"{r.provider}:{r.model}" for r in rows if r.status == "ok"}),
    }


def play(http: httpx.Client, intent: dict[str, Any], dishes: dict[str, DishFact], router: EvalRouter,
         commit: str = "") -> dict[str, Any]:
    """Run one intent to its end and judge it. Raises Interrupted if it stopped half way."""
    token, user_id = new_user(http, intent)
    conversation_id: int | None = None
    sent: list[str] = []
    used_answers: set[str] = set()
    latency = 0.0
    message, crash = intent["text"], None
    while True:
        waited_before, started = router.waited_seconds, time.monotonic()
        conversation_id, error = send(http, token, message, conversation_id)
        latency += (time.monotonic() - started) - (router.waited_seconds - waited_before)
        sent.append(message)
        messages = read_messages(conversation_id)
        state = read_state(user_id, messages)
        if router.stop:
            raise Interrupted(router.stop.message)
        if error:
            # A model that wrote an invalid request, or a crash in the agent: a real failure for the user.
            crash = f"{error.get('code')} ({error.get('kind') or 'agent error'})"
            if router.last_error is not None and error.get("kind"):
                crash += f": {public_text(str(router.last_error))}"
            outcome = "error"
            break
        move = next_move(intent, state, sent, used_answers)
        if move.outcome:
            outcome = move.outcome
            break
        message = move.send

    found = violations_of(intent, state.previews + state.orders, dishes)
    possible = bool(matching_dishes(intent, dishes))
    success, reason = judge(intent, outcome, state, sent.count("yes"), found, possible)
    if crash:
        success, reason = False, f"The agent failed: {crash}"
    return {
        "intent_id": intent["id"], "text": intent["text"], "profile": intent["profile"], "expect": intent["expect"],
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit,
        "success": success, "outcome": outcome, "reason": reason, "violations": found, "possible_in_data": possible,
        "tool_calls": sum(m["role"] == "tool" for m in messages), "user_messages": len(sent),
        "latency_ms": max(0, int(latency * 1000)), **llm_totals(conversation_id),
        "orders": [{"id": o.order_id, "total": o.total, "items": o.items} for o in state.orders],
        "user_id": user_id, "conversation_id": conversation_id, "transcript": messages,
    }


def run_all(intents: list[dict[str, Any]], router: EvalRouter, save: Callable[[dict[str, Any]], None],
            commit: str = "", say: Callable[[str], None] = print) -> list[int]:
    """Play the intents in order and save each finished one. Returns the ids that are left."""
    dishes = load_dishes()
    left = [i["id"] for i in intents]
    skipped = 0
    with running_app(router) as base_url, httpx.Client(base_url=base_url, timeout=None) as http:
        for intent in intents:
            say(f"[{intent['id']}] {intent['text']}")
            try:
                result = play(http, intent, dishes, router, commit)
            except Interrupted as reason:
                if router.stop.kind == "oversize" and skipped < MAX_SKIPS:
                    skipped += 1
                    say(f"    put off, not saved: {reason}")
                    router.skipped_until = router.stop.resume_at
                    router.stop = None
                    continue
                break
            save(result)
            left.remove(intent["id"])
            say(f"    {'PASS' if result['success'] else 'FAIL'}: {result['reason']} "
                f"({result['tool_calls']} tool calls, {result['latency_ms'] / 1000:.1f} s)")
    return left
