"""A running chat holds no database connection while the model thinks. The pool has 7, and the tool calls of
a chat need connections of their own, so chats that keep one could block each other and the whole app."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import anyio
import pytest
from sqlalchemy import select

from app.agent import store
from app.db import SessionLocal, engine
from app.models import Conversation
from tests.test_agent import (  # noqa: F401  (fixtures)
    DOSA, ScriptedLLM, chat, conversation_id, http, point_agent_at_live_server, results, say, text, use, use_llms, user,
)

CHATS = 12


class WaitingLLM(ScriptedLLM):
    """Each chat gets one tool call and then a text. Before each of the two replies, the model waits until the
    test opens the gate of that step. `waiting` counts the chats that wait at each gate."""

    def __init__(self):
        super().__init__("waiting", [])
        self.waiting = [0, 0]
        self.gates = [threading.Event(), threading.Event()]

    async def stream(self, messages, tools):
        step = 0 if messages[-1]["role"] == "user" else 1
        self.waiting[step] += 1
        while not self.gates[step].is_set():
            await anyio.sleep(0.02)
        self.replies.append(use(("add_to_cart", {"dish_id": DOSA})) if step == 0 else say("It is in your cart."))
        async for item in super().stream(messages, tools):  # takes the reply before any other chat can run
            yield item


def wait_until(check, seconds=10) -> bool:
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        time.sleep(0.02)
    return check()


def test_more_chats_than_connections_all_finish_and_hold_none_while_they_wait(http, user):  # noqa: F811
    assert CHATS > engine.pool.size() + engine.pool._max_overflow  # or the test proves nothing
    people = [user() for _ in range(CHATS)]
    llm = WaitingLLM()
    use_llms(llm)
    seen = []
    with ThreadPoolExecutor(CHATS) as pool:
        answers = [pool.submit(chat, http, headers, "add a masala dosa") for headers in people]
        try:
            for step in (0, 1):
                all_wait = wait_until(lambda: llm.waiting[step] == CHATS)
                wait_until(lambda: engine.pool.checkedout() == 0, 1)  # the last write may just be closing
                seen.append((all_wait, llm.waiting[step], engine.pool.checkedout()))
                started = time.monotonic()
                if all_wait:  # other requests still answer at once
                    assert http.get("/api/cart", headers=people[0]).status_code == 200
                    assert time.monotonic() - started < 2
                llm.gates[step].set()
        finally:
            for gate in llm.gates:
                gate.set()  # never leave the server with open streams
        streams = [answer.result(timeout=90) for answer in answers]
    assert seen == [(True, CHATS, 0), (True, CHATS, 0)]  # (all wait, how many, connections in use)
    for headers, events in zip(people, streams):
        assert results(events) == [("add_to_cart", None)] and text(events) == "It is in your cart."
        items = http.get("/api/cart", headers=headers).json()["items"]
        assert [(i["dish_id"], i["qty"]) for i in items] == [(DOSA, 1)]  # one dish each, in the own cart
    assert len({conversation_id(events) for events in streams}) == CHATS


@pytest.mark.parametrize("method, path, function", [
    ("POST", "/api/chat", "open_conversation"),
    ("GET", "/api/chat/conversations", "list_conversations"),
    ("GET", "/api/chat/conversations/{id}", "read_conversation"),
    ("DELETE", "/api/chat/conversations/{id}", "delete_conversation"),
])
def test_no_chat_route_holds_one_connection_while_it_asks_for_another(http, user, monkeypatch, method, path, function):  # noqa: F811
    use_llms(ScriptedLLM("fake-a", [say("Hello."), say("Hello again.")]))
    headers = user()
    path = path.format(id=conversation_id(chat(http, headers, "hi")))
    assert wait_until(lambda: engine.pool.checkedout() == 0, 2)
    real, held = getattr(store, function), []

    def spy(*args):
        held.append(engine.pool.checkedout())
        return real(*args)

    monkeypatch.setattr(store, function, spy)
    response = http.request(method, path, headers=headers, json={"message": "hi"} if method == "POST" else None)
    assert response.status_code in (200, 204) and held == [0]


def test_errors_before_the_stream_are_still_json_and_take_no_connection(http, user):  # noqa: F811
    use_llms(ScriptedLLM("fake-a", [say("Hello.")]))
    owner, other = user(), user()
    mine = conversation_id(chat(http, owner, "hi"))
    for headers, conversation, status in (({}, None, 401), ({"Authorization": "Bearer wrong"}, None, 401),
                                          ({"Authorization": "Bearer wrong"}, mine, 401), (other, mine, 404)):
        body = {"message": "hi"} | ({"conversation_id": conversation} if conversation else {})
        response = http.post("/api/chat", headers=headers, json=body)
        assert response.status_code == status and response.headers["content-type"] == "application/json"
        assert (response.headers.get("www-authenticate") == "Bearer") is (status == 401)
    with SessionLocal() as session:
        owner_id = session.scalar(select(Conversation.user_id).where(Conversation.id == mine))
    store.open_conversation(owner_id, mine, "")  # as if another worker answers in this conversation
    response = http.post("/api/chat", headers=owner, json={"message": "hi", "conversation_id": mine})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "CONVERSATION_BUSY"
    assert wait_until(lambda: engine.pool.checkedout() == 0, 2)
