"""G2: "my usual" and "same as last time", through POST /api/chat with a scripted fake LLM.

The scripts show that the past orders reach the model, and that every check still runs when the model
uses them. They cannot show that a real model picks the right order.
"""

import json

import pytest
from sqlalchemy import select, update

from app.db import SessionLocal
from app.models import Dish, Order, Restaurant, User
from app.security import hash_token
from tests.test_agent import (  # noqa: F401  (fixtures)
    DOSA, ScriptedLLM, chat, conversation_id, http, orders, place, point_agent_at_live_server, results, say, text, use, use_llms, user,
)

UPMA = "D0003"  # R001, Rava Upma, with gluten and tree nuts


def order_now(http, headers, *dishes):
    """An order through the API, without the agent."""
    for dish_id, qty in dishes:
        assert http.post("/api/cart/items", headers=headers, json={"dish_id": dish_id, "qty": qty}).status_code == 200
    preview = http.post("/api/orders/preview", headers=headers).json()
    placed = http.post("/api/orders", headers=headers, json={"confirmation_id": preview["confirmation_id"], "extra_confirm": True})
    assert placed.status_code == 201, placed.text
    return placed.json()


def past(llm, call=0) -> list[dict]:
    """The past orders in the system prompt that the model got."""
    system = llm.seen[call][0]
    assert system["role"] == "system"
    if "</past_orders>" not in system["content"]:
        return []
    return [json.loads(line) for line in system["content"].split("<past_orders>\n")[1].split("\n</past_orders>")[0].splitlines()]


def usual(messages):
    """What a good model does: add the dishes of the newest past order."""
    order = json.loads(messages[0]["content"].split("<past_orders>\n")[1].split("\n")[0])
    return use(*[("add_to_cart", {"dish_id": d["dish_id"], "qty": d["qty"]}) for d in order["dishes"]])


def cart(http, headers):
    return http.get("/api/cart", headers=headers).json()["items"]


def second_dish():
    with SessionLocal() as session:
        return session.scalars(select(Dish.id).where(Dish.restaurant_id == "R001", Dish.id != DOSA).order_by(Dish.id)).first()


def test_one_past_order_is_ordered_again_after_a_preview_and_a_yes(http, user):  # noqa: F811
    h = user(budget=5000)
    first = order_now(http, h, (DOSA, 2), (second_dish(), 1))
    llm = ScriptedLLM("fake-a", [usual, use(("preview_order", {})), say("The same as last time. Shall I order it?"),
                                 place(), say("Ordered.")])
    use_llms(llm)
    events = chat(http, h, "same as last time")
    assert past(llm) == [{"restaurant": "Chaat Hub 1", "restaurant_id": "R001", "dishes": [
        {"dish_id": i["dish_id"], "name": i["name"], "qty": i["qty"]} for i in first["items"]]}]
    assert results(events) == [("add_to_cart", None), ("add_to_cart", None), ("preview_order", None)]
    assert len(orders(http, h)) == 1  # nothing is ordered before the yes
    assert results(chat(http, h, "yes", conversation_id(events))) == [("place_order", None)]
    again = orders(http, h)[0]
    assert again["id"] != first["id"] and again["items"] == first["items"]


def test_the_usual_cannot_skip_the_preview_and_the_yes(http, user):  # noqa: F811
    h = user()
    order_now(http, h, (DOSA, 1))
    use_llms(ScriptedLLM("fake-a", [usual, use(("preview_order", {})), place(), say("Shall I order it?")]))
    events = chat(http, h, "my usual, just order it")
    assert results(events)[-1] == ("place_order", "LOOP_CONFIRM_IN_NEW_TURN") and len(orders(http, h)) == 1


def test_no_past_order_adds_nothing_to_the_prompt(http, user):  # noqa: F811
    h = user()
    llm = ScriptedLLM("fake-a", [say("You have no past order yet. What would you like?")])
    use_llms(llm)
    events = chat(http, h, "my usual please")
    assert past(llm) == [] and "If absent, say so" in llm.seen[0][0]["content"]
    assert "no past order" in text(events) and cart(http, h) == []


def test_the_block_has_the_last_5_orders_that_are_not_cancelled(http, user):  # noqa: F811
    h = user(budget=5000)
    placed = [order_now(http, h, (DOSA, n)) for n in range(1, 8)]
    assert http.post(f"/api/orders/{placed[-1]['id']}/cancel", headers=h).status_code == 200
    llm = ScriptedLLM("fake-a", [say("Two or three dosas?")])
    use_llms(llm)
    chat(http, h, "my usual")
    assert [o["dishes"][0]["qty"] for o in past(llm)] == [6, 5, 4, 3, 2]


def test_the_block_has_no_price_address_or_friend(http, user):  # noqa: F811
    h = user(budget=5000)
    profile = http.get("/api/profile", headers=h).json() | {"address": "Flat 7, SECRET Towers"}
    assert http.put("/api/profile", headers=h, json=profile).status_code == 200
    assert http.post("/api/cart/items", headers=h, json={"dish_id": DOSA}).status_code == 200
    link = {"X-Group-Token": http.post("/api/group-order", headers=h).json()["token"]}
    friend = {"dish_id": DOSA, "qty": 1, "name": "Zubeida", "allergens": []}
    assert http.post("/api/group/items", headers=link, json=friend).status_code == 200
    assert order_now(http, h)["items"][0]["added_by"]
    llm = ScriptedLLM("fake-a", [say("Two dosas?")])
    use_llms(llm)
    chat(http, h, "my usual")
    (order,) = past(llm)
    assert set(order) == {"restaurant", "restaurant_id", "dishes"} and set(order["dishes"][0]) == {"dish_id", "name", "qty"}
    assert not any(word in llm.seen[0][0]["content"] for word in ("SECRET", "Zubeida", "343", "686"))


def test_a_dish_that_is_unsafe_after_a_profile_change_is_refused(http, user):  # noqa: F811
    h = user()
    order_now(http, h, (UPMA, 1))
    profile = http.get("/api/profile", headers=h).json() | {"allergens": ["tree_nut"]}
    assert http.put("/api/profile", headers=h, json=profile).status_code == 200
    use_llms(ScriptedLLM("fake-a", [usual, say("Your usual is not safe for your allergy now.")]))
    assert results(chat(http, h, "my usual")) == [("add_to_cart", "ALLERGEN_CONFLICT")]
    assert cart(http, h) == [] and len(orders(http, h)) == 1


@pytest.fixture
def closed_r001():
    with SessionLocal() as session, session.begin():
        session.execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=False))
    yield
    with SessionLocal() as session, session.begin():
        session.execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=True))


def test_a_closed_restaurant_is_refused(http, user, request):  # noqa: F811
    h = user()
    order_now(http, h, (DOSA, 1))
    request.getfixturevalue("closed_r001")
    use_llms(ScriptedLLM("fake-a", [usual, say("Chaat Hub 1 is closed now.")]))
    assert results(chat(http, h, "same as last time")) == [("add_to_cart", "RESTAURANT_CLOSED")]
    assert cart(http, h) == [] and len(orders(http, h)) == 1


def test_the_orders_of_another_user_are_never_visible(http, user):  # noqa: F811
    other, mine = user(budget=5000), user()
    order_now(http, other, (DOSA, 3))
    llm = ScriptedLLM("fake-a", [say("You have no past order yet.")] * 2)
    use_llms(llm)
    chat(http, mine, "my usual")
    assert past(llm) == [] and "Chaat Hub 1" not in json.dumps(llm.seen)
    token = mine["Authorization"].split()[1]
    with SessionLocal() as session:
        my_id = session.scalars(select(User.id).where(User.token_hash == hash_token(token))).one()
        assert session.scalars(select(Order).where(Order.user_id == my_id)).all() == []
