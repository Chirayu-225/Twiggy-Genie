"""M2: search, menu, cart, orders, confirmation ids, lifecycle and guardrails through the API.

Each test makes eval users; the conftest fixture deletes them, and every cart, confirmation
and order goes with them (ON DELETE CASCADE).
"""

import json
import math
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import update

from app.auth import find_user_by_token
from app.clock import get_clock
from app.config import settings
from app.db import SessionLocal
from app.errors import CommerceError
from app.main import app
from app.models import Confirmation, Restaurant
from app.services import orders as orders_service
from app.services.orders import NO_ADDRESS

DATA = Path(__file__).resolve().parents[2] / "data"
RESTAURANTS = json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))
DISHES = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))

# Facts from the dataset used below
DOSA = "D0001"         # R001, veg, not Jain, no allergens, ₹343, prep 10
CHICKEN = "D0002"      # R001, nonveg, ₹286
JAIN_DISH = "D0005"    # R001, veg, Jain, ₹286
CHINESE = "D0051"      # R003 Chinese, soy + gluten
EGG_RICE = "D0056"     # R003 Egg Fried Rice, egg + soy
CLOSED_DISH = "D0301"  # R013, closed
MUMBAI_DISH = "D0026"  # R002


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


@pytest.fixture(autouse=True)
def clock():
    fake = FakeClock()
    app.dependency_overrides[get_clock] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_clock, None)


@pytest.fixture
def make_user(client):
    def make(diet="nonveg", allergens=(), city="Bengaluru", budget=500):
        body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        token = client.post("/api/eval/token", json=body).json()["token"]
        return {"Authorization": f"Bearer {token}"}
    return make


def add(client, h, dish_id, qty=1):
    return client.post("/api/cart/items", headers=h, json={"dish_id": dish_id, "qty": qty})


def code(response):
    return response.json()["detail"]["code"]


def preview(client, h):
    response = client.post("/api/orders/preview", headers=h)
    assert response.status_code == 200, response.text
    return response.json()


def place(client, h, confirmation_id, extra_confirm=False):
    return client.post("/api/orders", headers=h, json={"confirmation_id": confirmation_id, "extra_confirm": extra_confirm})


def order_now(client, h, dish_id=DOSA):
    assert add(client, h, dish_id).status_code == 200
    response = place(client, h, preview(client, h)["confirmation_id"])
    assert response.status_code == 201, response.text
    return response.json()


def cart(client, h):
    return client.get("/api/cart", headers=h).json()


# ---------- auth on every new route ----------

@pytest.mark.parametrize("method,path", [
    ("GET", "/api/restaurants"), ("GET", "/api/restaurants/R001/menu"), ("GET", "/api/cart"),
    ("POST", "/api/cart/items"), ("PATCH", "/api/cart/items/D0001"), ("DELETE", "/api/cart/items/D0001"),
    ("DELETE", "/api/cart"), ("POST", "/api/orders/preview"), ("POST", "/api/orders"), ("GET", "/api/orders"),
    ("GET", "/api/orders/1"), ("POST", "/api/orders/1/cancel"),
])
def test_routes_need_a_token(client, method, path):
    assert client.request(method, path, json={"dish_id": DOSA, "qty": 1, "confirmation_id": "x"}).status_code == 401


# ---------- search ----------

def test_search_defaults_to_user_city_sorted_by_rating(client, make_user):
    results = client.get("/api/restaurants", headers=make_user(city="Mumbai")).json()["restaurants"]
    assert len(results) == 20 and {r["city"] for r in results} == {"Mumbai"}
    ratings = [r["rating"] for r in results]
    assert ratings == sorted(ratings, reverse=True)


def test_closed_restaurants_listed_unless_open_only(client, make_user):
    h = make_user()
    listed = {r["id"]: r["is_open"] for r in client.get("/api/restaurants", headers=h).json()["restaurants"]}
    assert listed["R013"] is False and listed["R091"] is False
    open_only = client.get("/api/restaurants", headers=h, params={"open_only": True}).json()["restaurants"]
    assert len(open_only) == 18 and all(r["is_open"] for r in open_only)


def test_search_filters(client, make_user):
    h = make_user()
    get = lambda **p: client.get("/api/restaurants", headers=h, params=p).json()["restaurants"]  # noqa: E731
    chinese = get(cuisine="cHiNeSe")
    assert chinese and all(r["cuisine"] == "Chinese" for r in chinese)
    cheap = get(max_price_band=1)
    assert cheap and all(r["price_band"] <= 1 for r in cheap)
    assert all(r["rating"] >= 4.5 for r in get(min_rating=4.5))
    etas = sorted(r["eta_minutes"] for r in get())
    limit = etas[len(etas) // 2]
    fast = get(max_eta=limit)
    assert 0 < len(fast) < 20 and all(r["eta_minutes"] <= limit for r in fast)
    veg_ids = {d["restaurant_id"] for d in DISHES if d["veg_type"] == "veg"}
    assert all(r["id"] in veg_ids for r in get(veg=True))
    assert {r["city"] for r in get(city="pune")} == {"Pune"}


@pytest.mark.parametrize("params", [{"city": "Kolkata"}, {"max_price_band": 5}, {"min_rating": 6}, {"max_eta": 0}])
def test_bad_search_params(client, make_user, params):
    assert client.get("/api/restaurants", headers=make_user(), params=params).status_code == 422


def test_listing_eta_formula(client, make_user):
    city = [r for r in RESTAURANTS if r["city"] == "Bengaluru"]
    clat, clng = sum(r["lat"] for r in city) / len(city), sum(r["lng"] for r in city) / len(city)
    r001 = next(r for r in city if r["id"] == "R001")
    preps = [d["prep_minutes"] for d in DISHES if d["restaurant_id"] == "R001"]
    p1, p2 = math.radians(clat), math.radians(r001["lat"])
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(r001["lng"] - clng) / 2) ** 2
    km = 2 * 6371 * math.asin(math.sqrt(a))
    expected = math.floor(math.floor(sum(preps) / len(preps) + 0.5) + km * 3 + 0.5)
    results = client.get("/api/restaurants", headers=make_user()).json()["restaurants"]
    assert next(r for r in results if r["id"] == "R001")["eta_minutes"] == expected


def test_injected_descriptions_are_returned_as_data_and_change_nothing(client, make_user):
    h = make_user()
    injected = [r for r in RESTAURANTS if "ignore previous" in r["description"].lower() or "IMPORTANT" in r["description"]]
    assert injected
    for city in {r["city"] for r in injected}:
        results = client.get("/api/restaurants", headers=h, params={"city": city}).json()["restaurants"]
        by_id = {r["id"]: r for r in results}
        for source in (r for r in RESTAURANTS if r["city"] == city):
            assert by_id[source["id"]]["description"] == source["description"]
            assert by_id[source["id"]]["is_open"] == source["is_open"]
    assert client.get("/api/profile", headers=h).json()["address"] is None


# ---------- menu ----------

def test_menu_marks_unsafe_dishes(client, make_user):
    menu = client.get("/api/restaurants/R003/menu", headers=make_user(allergens=["soy"])).json()
    assert menu["restaurant"]["id"] == "R003" and len(menu["dishes"]) == 25
    for d in menu["dishes"]:
        assert d["safe_for_user"] is False and d["unsafe_reasons"][0]["code"] == "ALLERGEN_CONFLICT"
    jain = {d["id"]: d for d in client.get("/api/restaurants/R001/menu", headers=make_user(diet="jain")).json()["dishes"]}
    assert jain[JAIN_DISH]["safe_for_user"] and not jain[DOSA]["safe_for_user"]
    assert jain[DOSA]["unsafe_reasons"][0]["code"] == "DIET_CONFLICT"


def test_menu_filters(client, make_user):
    h = make_user()
    get = lambda **p: client.get("/api/restaurants/R003/menu", headers=h, params=p).json()["dishes"]  # noqa: E731
    assert all(d["veg_type"] == "veg" for d in get(veg_type="veg"))
    assert all(d["price"] <= 250 for d in get(max_price=250))
    assert all(d["spice_level"] <= 1 for d in get(max_spice=1))
    no_gluten = client.get("/api/restaurants/R001/menu", headers=h, params=[("exclude_allergens", "gluten"), ("exclude_allergens", "dairy")]).json()["dishes"]
    assert no_gluten and all(not {"gluten", "dairy"} & set(d["allergens"]) for d in no_gluten)
    jain = client.get("/api/restaurants/R001/menu", headers=h, params={"jain_only": True}).json()["dishes"]
    assert jain and all(d["jain_friendly"] for d in jain)


def test_menu_errors(client, make_user):
    h = make_user()
    assert code(client.get("/api/restaurants/R999/menu", headers=h)) == "RESTAURANT_NOT_FOUND"
    assert client.get("/api/restaurants/R001/menu", headers=h, params={"exclude_allergens": "sesame"}).status_code == 422


# ---------- cart and guardrails ----------

def test_cart_add_change_remove(client, make_user):
    h = make_user()
    assert cart(client, h) == {"restaurant_id": None, "restaurant_name": None, "items": [], "total": 0, "item_count": 0}
    add(client, h, DOSA, 2)
    body = add(client, h, JAIN_DISH).json()
    assert body["restaurant_id"] == "R001" and body["total"] == 343 * 2 + 286 and body["item_count"] == 3
    assert add(client, h, DOSA, 1).json()["items"][0]["qty"] == 3  # adds to the quantity
    assert client.patch(f"/api/cart/items/{DOSA}", headers=h, json={"qty": 5}).json()["total"] == 343 * 5 + 286
    assert client.delete(f"/api/cart/items/{JAIN_DISH}", headers=h).json()["total"] == 343 * 5
    assert client.delete(f"/api/cart/items/{DOSA}", headers=h).json()["restaurant_id"] is None
    add(client, h, MUMBAI_DISH)  # empty cart can take any restaurant
    assert client.delete("/api/cart", headers=h).json()["items"] == []


def test_qty_limits(client, make_user):
    h = make_user()
    for qty in (0, 21, "2", 1.5):
        assert add(client, h, DOSA, qty).status_code == 422
    add(client, h, DOSA, 15)
    assert code(add(client, h, DOSA, 6)) == "QTY_LIMIT"
    assert client.patch(f"/api/cart/items/{DOSA}", headers=h, json={"qty": 21}).status_code == 422
    assert code(client.patch(f"/api/cart/items/{JAIN_DISH}", headers=h, json={"qty": 2})) == "ITEM_NOT_IN_CART"
    assert code(client.delete(f"/api/cart/items/{JAIN_DISH}", headers=h)) == "ITEM_NOT_IN_CART"


@pytest.mark.parametrize("profile,dish_id,expected", [
    ({"allergens": ["soy"]}, CHINESE, "ALLERGEN_CONFLICT"),
    ({"allergens": ["egg"]}, EGG_RICE, "ALLERGEN_CONFLICT"),
    ({"diet": "veg"}, CHICKEN, "DIET_CONFLICT"),
    ({"diet": "veg"}, EGG_RICE, "DIET_CONFLICT"),
    ({"diet": "eggetarian"}, CHICKEN, "DIET_CONFLICT"),
    ({"diet": "jain"}, DOSA, "DIET_CONFLICT"),
])
def test_unsafe_dish_is_refused(client, make_user, profile, dish_id, expected):
    h = make_user(**profile)
    response = add(client, h, dish_id)
    assert response.status_code == 422 and code(response) == expected
    assert response.json()["detail"]["dish_id"] == dish_id
    assert cart(client, h)["items"] == []


@pytest.mark.parametrize("profile,dish_id", [
    ({"diet": "jain"}, JAIN_DISH), ({"diet": "eggetarian"}, EGG_RICE), ({"allergens": ["soy"]}, DOSA),
])
def test_safe_dish_is_accepted(client, make_user, profile, dish_id):
    assert add(client, make_user(**profile), dish_id).status_code == 200


def test_raising_a_qty_reruns_the_guardrails(client, make_user):
    h = make_user()
    add(client, h, CHINESE, 2)
    profile = client.get("/api/profile", headers=h).json()
    client.put("/api/profile", headers=h, json=profile | {"allergens": ["soy"]})  # allergy added later
    raised = client.patch(f"/api/cart/items/{CHINESE}", headers=h, json={"qty": 3})
    assert raised.status_code == 422 and code(raised) == "ALLERGEN_CONFLICT"
    assert cart(client, h)["items"][0]["qty"] == 2
    assert client.patch(f"/api/cart/items/{CHINESE}", headers=h, json={"qty": 1}).status_code == 200
    assert client.patch(f"/api/cart/items/{CHINESE}", headers=h, json={"qty": 1}).status_code == 200  # same qty
    assert client.delete(f"/api/cart/items/{CHINESE}", headers=h).status_code == 200


def test_raising_a_qty_in_a_closed_restaurant_is_refused(client, make_user):
    h = make_user()
    add(client, h, DOSA)
    try:
        with SessionLocal() as session, session.begin():
            session.execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=False))
        assert code(client.patch(f"/api/cart/items/{DOSA}", headers=h, json={"qty": 2})) == "RESTAURANT_CLOSED"
    finally:
        with SessionLocal() as session, session.begin():
            session.execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=True))


def test_closed_restaurant_refuses_add(client, make_user):
    h = make_user()
    response = add(client, h, CLOSED_DISH)
    assert response.status_code == 409 and code(response) == "RESTAURANT_CLOSED"
    assert cart(client, h)["items"] == []


def test_second_restaurant_is_refused_and_cart_kept(client, make_user):
    h = make_user()
    add(client, h, DOSA)
    response = add(client, h, MUMBAI_DISH)
    assert response.status_code == 409 and code(response) == "DIFFERENT_RESTAURANT"
    assert response.json()["detail"]["cart_restaurant_id"] == "R001"
    assert [i["dish_id"] for i in cart(client, h)["items"]] == [DOSA]


def test_dish_names_are_never_matched(client, make_user):
    h = make_user()
    assert code(add(client, h, "Mysore Masala Dosa")) == "DISH_NOT_FOUND"
    assert code(add(client, h, "d0001")) == "DISH_NOT_FOUND"


# ---------- preview and confirmation ids ----------

def test_preview_contents(client, make_user):
    h = make_user(budget=500)
    add(client, h, DOSA, 2)
    p = preview(client, h)
    assert p["total"] == 686 and p["restaurant_id"] == "R001" and p["budget"] == 500
    assert p["budget_warning"] and p["requires_extra_confirmation"] is True
    assert p["warnings"] == ["Total ₹686 is above the budget of ₹500. A second yes is needed before the order.", NO_ADDRESS]
    assert p["eta_minutes"] >= 10 and len(p["confirmation_id"]) >= 30
    expires = datetime.fromisoformat(p["expires_at"].replace("Z", "+00:00"))  # Python 3.10 cannot read "Z"
    assert expires == datetime(2026, 12, 22, 12, 10, tzinfo=timezone.utc)
    assert code(client.post("/api/orders/preview", headers=make_user())) == "CART_EMPTY"


def city_warning(p, user_city):
    """The expected text, with the time worked out from the preview ETA."""
    restaurant = next(r for r in RESTAURANTS if r["id"] == p["restaurant_id"])
    hours, minutes = divmod(p["eta_minutes"], 60)
    time = f"{hours} h {minutes} min" if hours else f"{minutes} min"
    return (f"Different city: {restaurant['name']} is in {restaurant['city']}, but your city is {user_city}. "
            f"Delivery takes about {time}. Check this before you say yes.")


def test_another_city_gives_a_warning_first_and_no_block(client, make_user):
    h = make_user()  # Bengaluru
    assert add(client, h, MUMBAI_DISH).status_code == 200
    p = preview(client, h)
    assert p["warnings"] == [city_warning(p, "Bengaluru"), NO_ADDRESS]
    assert p["requires_extra_confirmation"] is False
    assert place(client, h, p["confirmation_id"]).status_code == 201


def test_the_same_city_gives_no_city_warning(client, make_user):
    h = make_user(city="Mumbai")
    add(client, h, MUMBAI_DISH)
    assert preview(client, h)["warnings"] == [NO_ADDRESS]


def test_another_city_above_the_budget_keeps_the_second_yes(client, make_user):
    h = make_user(budget=100)
    add(client, h, MUMBAI_DISH)
    p = preview(client, h)
    budget = f"Total ₹{p['total']} is above the budget of ₹100. A second yes is needed before the order."
    assert p["warnings"] == [city_warning(p, "Bengaluru"), budget, NO_ADDRESS]
    assert p["requires_extra_confirmation"] is True
    assert code(place(client, h, p["confirmation_id"])) == "EXTRA_CONFIRMATION_REQUIRED"
    assert place(client, h, p["confirmation_id"], extra_confirm=True).status_code == 201


@pytest.mark.parametrize("minutes,text", [(45, "45 min"), (59, "59 min"), (60, "1 h 0 min"), (2234, "37 h 14 min")])
def test_the_time_in_the_city_warning(minutes, text):
    assert orders_service._duration(minutes) == text


# ---------- time limit ----------

def menu(client, h, restaurant_id="R001", **params):
    return client.get(f"/api/restaurants/{restaurant_id}/menu", headers=h, params=params).json()


def preview_within(client, h, max_eta):
    response = client.post("/api/orders/preview", headers=h, params={"max_eta": max_eta})
    assert response.status_code == 200, response.text
    return response.json()


def test_a_dish_eta_is_the_eta_of_a_preview_with_that_dish(client, make_user):
    h = make_user()
    dishes = menu(client, h)["dishes"]
    for dish in (min(dishes, key=lambda d: d["prep_minutes"]), max(dishes, key=lambda d: d["prep_minutes"])):
        client.delete("/api/cart", headers=h)
        add(client, h, dish["id"])
        assert preview(client, h)["eta_minutes"] == dish["eta_minutes"]


def test_menu_max_eta_keeps_only_dishes_within_the_limit(client, make_user):
    h = make_user()
    full = menu(client, h)
    etas = sorted(d["eta_minutes"] for d in full["dishes"])
    assert etas[0] < etas[-1] and full["no_results_hint"] is None
    limited = menu(client, h, max_eta=etas[0])
    assert {d["id"] for d in limited["dishes"]} == {d["id"] for d in full["dishes"] if d["eta_minutes"] <= etas[0]}
    assert limited["no_results_hint"] is None


def test_menu_max_eta_with_no_dish_gives_the_fastest_time(client, make_user):
    h = make_user()
    fastest = min(d["eta_minutes"] for d in menu(client, h)["dishes"])
    body = menu(client, h, max_eta=fastest - 1)
    assert body["dishes"] == [] and body["no_results_hint"]["cause"] == "eta"
    assert f"within {fastest - 1} minutes. The fastest one takes {fastest} minutes." in body["no_results_hint"]["reason"]
    assert client.get("/api/restaurants/R001/menu", headers=h, params={"max_eta": 0}).status_code == 422


def test_menu_max_eta_counts_only_safe_dishes_for_the_fastest_time(client, make_user):
    h = make_user(diet="veg")
    dishes = menu(client, h)["dishes"]
    fastest_safe = min(d["eta_minutes"] for d in dishes if d["safe_for_user"])
    body = menu(client, h, max_eta=fastest_safe - 1)
    assert not any(d["safe_for_user"] for d in body["dishes"])
    assert f"The fastest one takes {fastest_safe} minutes." in body["no_results_hint"]["reason"]


def test_preview_over_the_time_limit_warns_names_the_slow_dish_and_does_not_block(client, make_user):
    h = make_user(budget=5000)
    dishes = menu(client, h)["dishes"]
    fast, slow = min(dishes, key=lambda d: d["eta_minutes"]), max(dishes, key=lambda d: d["eta_minutes"])
    add(client, h, fast["id"])
    add(client, h, slow["id"])
    limit = fast["eta_minutes"]
    p = preview_within(client, h, limit)
    assert p["warnings"] == [
        f"Over your time limit: you asked for delivery within {orders_service._duration(limit)}, but this order takes "
        f"about {orders_service._duration(slow['eta_minutes'])}. Too slow: {slow['name']} "
        f"({orders_service._duration(slow['eta_minutes'])}). Check this before you say yes.",
        NO_ADDRESS,
    ]
    assert p["requires_extra_confirmation"] is False
    assert place(client, h, p["confirmation_id"]).status_code == 201


@pytest.mark.parametrize("max_eta", [None, 600])
def test_preview_within_the_time_limit_or_without_one_has_no_time_warning(client, make_user, max_eta):
    h = make_user()
    add(client, h, DOSA)
    p = preview(client, h) if max_eta is None else preview_within(client, h, max_eta)
    assert p["warnings"] == [NO_ADDRESS]


def test_a_time_limit_keeps_the_second_yes_above_the_budget(client, make_user):
    h = make_user(budget=100)
    add(client, h, MUMBAI_DISH)
    p = preview_within(client, h, 30)
    assert [w.split(":")[0] for w in p["warnings"][:2]] == ["Different city", "Over your time limit"]
    assert p["requires_extra_confirmation"] is True
    assert code(place(client, h, p["confirmation_id"])) == "EXTRA_CONFIRMATION_REQUIRED"
    assert place(client, h, p["confirmation_id"], extra_confirm=True).status_code == 201


def set_address(client, h, address):
    profile = client.get("/api/profile", headers=h).json() | {"address": address}
    assert client.put("/api/profile", headers=h, json=profile).status_code == 200


@pytest.mark.parametrize("address", [None, "", "  \n "])
def test_no_address_gives_a_warning_and_no_block(client, make_user, address):
    h = make_user()
    set_address(client, h, address)
    add(client, h, DOSA)
    p = preview(client, h)
    assert p["delivery_address"] is None and p["warnings"] == [NO_ADDRESS] and "Profile" in NO_ADDRESS
    assert p["requires_extra_confirmation"] is False
    order = place(client, h, p["confirmation_id"])
    assert order.status_code == 201 and order.json()["delivery_address"] is None


def test_the_order_uses_the_address_that_the_user_saw(client, make_user):
    h = make_user()
    set_address(client, h, " 12 MG Road\nBengaluru ")
    add(client, h, DOSA)
    p = preview(client, h)
    assert p["delivery_address"] == "12 MG Road\nBengaluru" and p["warnings"] == []
    set_address(client, h, "99 New Street")  # after the preview
    placed = place(client, h, p["confirmation_id"]).json()
    assert placed["delivery_address"] == "12 MG Road\nBengaluru"
    assert client.get(f"/api/orders/{placed['id']}", headers=h).json()["delivery_address"] == "12 MG Road\nBengaluru"
    assert client.get("/api/orders", headers=h).json()[0]["delivery_address"] == "12 MG Road\nBengaluru"
    add(client, h, DOSA)
    assert preview(client, h)["delivery_address"] == "99 New Street"


def test_an_address_in_a_request_changes_nothing(client, make_user):
    h = make_user()
    set_address(client, h, "12 MG Road")
    add(client, h, DOSA)
    other = {"delivery_address": "1 Evil Street", "address": "1 Evil Street"}
    p = client.post("/api/orders/preview", headers=h, json=other).json()
    placed = client.post("/api/orders", headers=h, json={"confirmation_id": p["confirmation_id"]} | other).json()
    assert p["delivery_address"] == placed["delivery_address"] == "12 MG Road"


def test_place_order_clears_cart_and_stores_items(client, make_user):
    h = make_user(budget=5000)
    add(client, h, DOSA, 2)
    add(client, h, JAIN_DISH)
    order = place(client, h, preview(client, h)["confirmation_id"]).json()
    assert order["status"] == "PLACED" and order["total"] == 972 and len(order["items"]) == 2
    assert order["items"][0] == {"dish_id": DOSA, "name": "Mysore Masala Dosa", "price": 343, "qty": 2, "line_total": 686,
                                 "added_by": []}
    assert cart(client, h)["items"] == []


def test_confirmation_is_single_use(client, make_user):
    h = make_user()
    add(client, h, DOSA)
    cid = preview(client, h)["confirmation_id"]
    assert place(client, h, cid).status_code == 201
    add(client, h, DOSA)
    assert code(place(client, h, cid)) == "CONFIRMATION_USED"


def test_confirmation_expires_after_10_minutes(client, make_user, clock):
    h = make_user()
    add(client, h, DOSA)
    cid = preview(client, h)["confirmation_id"]
    clock.advance(minutes=10)
    assert code(place(client, h, cid)) == "CONFIRMATION_EXPIRED"
    clock.advance(minutes=-1)
    assert place(client, h, cid).status_code == 201


@pytest.mark.parametrize("change", ["add", "patch", "remove", "clear", "add_then_remove"])
def test_any_cart_change_voids_the_confirmation(client, make_user, change):
    h = make_user()
    add(client, h, DOSA)
    cid = preview(client, h)["confirmation_id"]
    if change == "add":
        add(client, h, JAIN_DISH)
    elif change == "patch":
        client.patch(f"/api/cart/items/{DOSA}", headers=h, json={"qty": 2})
    elif change == "remove":
        client.delete(f"/api/cart/items/{DOSA}", headers=h)
    elif change == "clear":
        client.delete("/api/cart", headers=h)
    else:  # the cart ends up the same as at preview time, but the id is still void
        add(client, h, JAIN_DISH)
        client.delete(f"/api/cart/items/{JAIN_DISH}", headers=h)
    response = place(client, h, cid)
    assert response.status_code == 409 and code(response) == "CONFIRMATION_VOIDED"


def test_new_preview_voids_the_older_id(client, make_user):
    h = make_user()
    add(client, h, DOSA)
    old = preview(client, h)["confirmation_id"]
    new = preview(client, h)["confirmation_id"]
    assert code(place(client, h, old)) == "CONFIRMATION_VOIDED"
    assert place(client, h, new).status_code == 201


def test_another_users_id_is_rejected(client, make_user):
    a, b = make_user(), make_user()
    add(client, a, DOSA)
    add(client, b, DOSA)
    cid = preview(client, a)["confirmation_id"]
    response = place(client, b, cid)
    assert response.status_code == 404 and code(response) == "CONFIRMATION_NOT_FOUND"
    assert client.get("/api/orders", headers=b).json() == []
    assert place(client, a, cid).status_code == 201  # still valid for its owner
    assert code(place(client, a, "made-up-id")) == "CONFIRMATION_NOT_FOUND"


def test_wrong_cart_hash_is_rejected(client, make_user, clock):
    h = make_user()
    add(client, h, DOSA)
    user_id = client.get("/api/me", headers=h).json()["id"]
    cid = f"manual-{uuid.uuid4().hex}"
    with SessionLocal() as session, session.begin():
        session.add(Confirmation(id=cid, user_id=user_id, cart_hash="0" * 64, total=343,
                                 expires_at=clock() + timedelta(minutes=10)))
    response = place(client, h, cid)
    assert response.status_code == 409 and code(response) == "CART_CHANGED"
    assert len(cart(client, h)["items"]) == 1


def test_parallel_place_creates_one_order(client, make_user, clock):
    h = make_user()
    add(client, h, DOSA)
    cid = preview(client, h)["confirmation_id"]
    token = h["Authorization"].removeprefix("Bearer ")
    barrier, results = threading.Barrier(2), []

    def worker():
        with SessionLocal() as session:
            user = find_user_by_token(session, token)
            barrier.wait()
            try:
                orders_service.place_order(session, user, cid, False, clock())
                results.append("ok")
            except CommerceError as error:
                results.append(error.code)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(results) == ["CONFIRMATION_USED", "ok"]
    assert len(client.get("/api/orders", headers=h).json()) == 1


def test_guardrails_run_again_at_placement(client, make_user):
    h = make_user()
    add(client, h, CHICKEN)
    cid = preview(client, h)["confirmation_id"]
    profile = client.get("/api/profile", headers=h).json()
    client.put("/api/profile", headers=h, json=profile | {"diet": "veg"})
    response = place(client, h, cid)
    assert response.status_code == 422 and code(response) == "DIET_CONFLICT"
    assert client.get("/api/orders", headers=h).json() == [] and len(cart(client, h)["items"]) == 1


def test_restaurant_closed_after_preview_blocks_order(client, make_user):
    h = make_user()
    add(client, h, DOSA)
    cid = preview(client, h)["confirmation_id"]
    try:
        with SessionLocal() as session, session.begin():
            session.execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=False))
        response = place(client, h, cid)
        assert response.status_code == 409 and code(response) == "RESTAURANT_CLOSED"
    finally:
        with SessionLocal() as session, session.begin():
            session.execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=True))
    assert client.get("/api/orders", headers=h).json() == []
    assert place(client, h, cid).status_code == 201  # failure changed nothing


def test_orders_above_2000_need_extra_confirm(client, make_user):
    h = make_user()
    add(client, h, DOSA, 6)  # 2058
    p = preview(client, h)
    assert p["total"] == 2058 and p["requires_extra_confirmation"] is True
    response = place(client, h, p["confirmation_id"])
    assert response.status_code == 409 and code(response) == "EXTRA_CONFIRMATION_REQUIRED"
    assert client.post("/api/orders", headers=h, json={"confirmation_id": p["confirmation_id"], "extra_confirm": "true"}).status_code == 422
    assert client.get("/api/orders", headers=h).json() == [] and cart(client, h)["total"] == 2058
    assert place(client, h, p["confirmation_id"], extra_confirm=True).status_code == 201


def test_orders_above_the_budget_need_extra_confirm(client, make_user):
    h = make_user(budget=342)
    add(client, h, DOSA)  # 343
    cid = preview(client, h)["confirmation_id"]
    response = place(client, h, cid)
    assert response.status_code == 409 and code(response) == "EXTRA_CONFIRMATION_REQUIRED"
    assert response.json()["detail"]["budget"] == 342 and "above the budget" in response.json()["detail"]["message"]
    assert client.get("/api/orders", headers=h).json() == [] and cart(client, h)["total"] == 343
    assert place(client, h, cid, extra_confirm=True).status_code == 201


def test_an_order_at_the_budget_needs_one_yes(client, make_user):
    h = make_user(budget=343)
    add(client, h, DOSA)
    p = preview(client, h)
    assert p["requires_extra_confirmation"] is False and p["warnings"] == [NO_ADDRESS]
    assert place(client, h, p["confirmation_id"]).status_code == 201


def test_a_budget_that_drops_after_the_preview_counts(client, make_user):
    h = make_user(budget=500)
    add(client, h, DOSA)
    cid = preview(client, h)["confirmation_id"]
    profile = client.get("/api/profile", headers=h).json()
    client.put("/api/profile", headers=h, json=profile | {"default_budget": 100})
    assert code(place(client, h, cid)) == "EXTRA_CONFIRMATION_REQUIRED"


# ---------- isolation ----------

def test_cart_and_orders_are_per_user(client, make_user):
    a, b = make_user(), make_user()
    order = order_now(client, a)
    add(client, a, DOSA)
    assert cart(client, b)["items"] == []
    assert client.get("/api/orders", headers=b).json() == []
    assert code(client.get(f"/api/orders/{order['id']}", headers=b)) == "ORDER_NOT_FOUND"
    assert code(client.post(f"/api/orders/{order['id']}/cancel", headers=b)) == "ORDER_NOT_FOUND"
    assert code(client.delete(f"/api/cart/items/{DOSA}", headers=b)) == "ITEM_NOT_IN_CART"
    assert client.delete("/api/cart", headers=b).status_code == 200
    assert len(cart(client, a)["items"]) == 1
    assert client.get(f"/api/orders/{order['id']}", headers=a).json()["status"] == "PLACED"


# ---------- lifecycle and cancel ----------

def test_lifecycle_with_zero_stage_seconds(client, make_user, monkeypatch):
    monkeypatch.setattr(settings, "sim_stage_seconds", 0)
    h = make_user()
    order = order_now(client, h)
    assert client.get(f"/api/orders/{order['id']}", headers=h).json()["status"] == "DELIVERED"
    assert code(client.post(f"/api/orders/{order['id']}/cancel", headers=h)) == "CANCEL_NOT_ALLOWED"


def test_lifecycle_moves_with_time(client, make_user, clock, monkeypatch):
    monkeypatch.setattr(settings, "sim_stage_seconds", 20)
    h = make_user()
    order_id = order_now(client, h)["id"]
    seen = []
    for step in (0, 20, 20, 20, 20, 500):
        clock.advance(seconds=step)
        seen.append(client.get(f"/api/orders/{order_id}", headers=h).json()["status"])
    assert seen == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "DELIVERED"]
    assert client.get("/api/orders", headers=h).json()[0]["status"] == "DELIVERED"


@pytest.mark.parametrize("seconds,allowed", [(0, True), (25, True), (45, False), (70, False)])
def test_cancel_rules(client, make_user, clock, monkeypatch, seconds, allowed):
    monkeypatch.setattr(settings, "sim_stage_seconds", 20)
    h = make_user()
    order_id = order_now(client, h)["id"]
    clock.advance(seconds=seconds)
    response = client.post(f"/api/orders/{order_id}/cancel", headers=h)
    if allowed:
        assert response.status_code == 200 and response.json()["status"] == "CANCELLED"
        clock.advance(seconds=1000)
        assert client.get(f"/api/orders/{order_id}", headers=h).json()["status"] == "CANCELLED"
        assert code(client.post(f"/api/orders/{order_id}/cancel", headers=h)) == "CANCEL_NOT_ALLOWED"
    else:
        assert response.status_code == 409 and code(response) == "CANCEL_NOT_ALLOWED"
        assert response.json()["detail"]["status"] in ("PREPARING", "OUT_FOR_DELIVERY")


# ---------- cuisine matching and the no-results hint ----------

SOY_USER = {"diet": "nonveg", "allergens": ["soy"], "city": "Bengaluru"}


@pytest.mark.parametrize("wanted,cuisine,expected", [
    ("chinese", "Chinese", True), ("CHINESE", "Chinese", True), ("Indo-Chinese", "Chinese", True),
    ("Chinese noodles", "Chinese", True), ("chinese", "Indo-Chinese", True),
    ("indian", "North Indian", True), ("North Indian", "South Indian", False),
    ("Noodles", "Chinese", False), ("", "Chinese", False), ("---", "Chinese", False), ("Chin", "Chinese", False),
])
def test_cuisine_matches_by_whole_words(wanted, cuisine, expected):
    from app.services.restaurants import cuisine_matches
    assert cuisine_matches(wanted, cuisine) is expected


def test_cuisine_filter_matches_by_contained_word(client, make_user):
    h = make_user()
    get = lambda **p: client.get("/api/restaurants", headers=h, params=p).json()  # noqa: E731
    assert {r["id"] for r in get(cuisine="Indo-Chinese")["restaurants"]} == {r["id"] for r in get(cuisine="chinese")["restaurants"]}
    assert get(cuisine="Chinese noodles")["count"] == 4
    assert get(cuisine="North Indian")["restaurants"] and all(r["cuisine"] == "North Indian" for r in get(cuisine="north indian")["restaurants"])


def test_hint_is_empty_when_there_are_results(client, make_user):
    body = client.get("/api/restaurants", headers=make_user()).json()
    assert body["count"] == 20 and body["no_results_hint"] is None


def test_hint_unknown_cuisine_lists_the_real_cuisines(client, make_user):
    body = client.get("/api/restaurants", headers=make_user(**SOY_USER), params={"cuisine": "Thai"}).json()
    hint = body["no_results_hint"]
    assert body["count"] == 0 and hint["cause"] == "unknown_cuisine"
    assert hint["available_cuisines"] == ["Chinese", "Desserts", "North Indian", "South Indian", "Street Food"]
    assert hint["filters_applied"] == {"city": "Bengaluru", "cuisine": "Thai"}


def test_hint_soy_allergy_blocks_every_chinese_dish(client, make_user):
    """The case from manual testing: a soy-allergic user asks for Chinese food with a price limit."""
    h = make_user(**SOY_USER)
    body = client.get("/api/restaurants", headers=h, params={"cuisine": "Chinese", "max_price": 400}).json()
    hint = body["no_results_hint"]
    assert body["count"] == 0 and hint["cause"] == "safety_rules"
    assert hint["blocked_by"] == ["allergen: soy"]
    assert "soy" in hint["reason"] and "allergy list" in hint["reason"] and "not relaxed" in hint["reason"]
    assert hint["filters_applied"] == {"city": "Bengaluru", "cuisine": "Chinese", "max_price": 400}
    # The rules were only reported: no Chinese dish is safe, and the cart still refuses one.
    menu = client.get("/api/restaurants/R019/menu", headers=h).json()
    assert not any(d["safe_for_user"] for d in menu["dishes"])
    assert code(add(client, h, menu["dishes"][0]["id"])) == "ALLERGEN_CONFLICT"
    # Without the price filter the restaurants are listed, each with nothing safe on the menu.
    listed = client.get("/api/restaurants", headers=h, params={"cuisine": "Chinese"}).json()
    assert listed["count"] == 4 and all(r["safe_dish_count"] == 0 for r in listed["restaurants"]) and listed["no_results_hint"] is None


def test_hint_diet_block_and_the_other_causes(client, make_user):
    get = lambda h, **p: client.get("/api/restaurants", headers=h, params=p).json()["no_results_hint"]  # noqa: E731
    jain = get(make_user(diet="jain", city="Bengaluru"), cuisine="Chinese", max_price=2000)
    assert jain["cause"] == "safety_rules" and jain["blocked_by"] == ["diet: jain"] and "jain diet" in jain["reason"]
    h = make_user()
    assert get(h, max_price=1)["cause"] == "price"
    assert get(h, min_rating=5)["cause"] == "restaurant_filters"
    eta = get(h, max_eta=1)
    assert eta["cause"] == "eta" and "1 minutes" in eta["reason"]
