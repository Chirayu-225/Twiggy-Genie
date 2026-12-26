"""M3: the MCP server, tested with the SDK's own client over real HTTP.

The app runs on a free local port (the live_url fixture in conftest.py).
"""

import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import anyio
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import func, select

import app.mcp_server as mcp_server
from app.db import SessionLocal
from app.models import Confirmation

REQUIRED = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order"}
CART_TOOLS = {"update_cart_item", "remove_from_cart", "clear_cart"}
TOOLS = REQUIRED | CART_TOOLS
READ_ONLY = {"search_restaurants", "get_menu", "view_cart"}
DOSA, CHICKEN, JAIN_DISH, CHINESE, EGG_RICE = "D0001", "D0002", "D0005", "D0051", "D0056"
R007_DISH, R058_DISH = "D0151", "D1426"  # first dish of each injected restaurant


@pytest.fixture(scope="module")
def base_url(live_url):
    return live_url


@pytest.fixture
def http(base_url):
    with httpx2.Client(base_url=base_url, timeout=30) as client:
        yield client


@pytest.fixture
def new_token(http):
    def make(diet="nonveg", allergens=(), city="Bengaluru", budget=500):
        body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        response = http.post("/api/eval/token", json=body)
        assert response.status_code == 200, response.text
        return response.json()["token"]
    return make


@asynccontextmanager
async def connect(base_url, token):
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as http_client:
        async with Client(streamable_http_client(f"{base_url}/mcp", http_client=http_client)) as client:
            yield client


def run(base_url, token, steps):
    """Run async steps(client) with a connected MCP client and return what they return."""
    async def main():
        async with connect(base_url, token) as client:
            return await steps(client)
    return anyio.run(main)


def ok(result):
    assert not result.is_error, result.content
    return result.structured_content


def error_code(result):
    assert result.is_error
    return json.loads(result.content[0].text)["code"]


def rest(http, token, method, path, **kwargs):
    return http.request(method, path, headers={"Authorization": f"Bearer {token}"}, **kwargs)


# ---------- connection, auth, schemas ----------

def test_lists_the_11_tools_with_schemas_and_hints(base_url, new_token):
    async def steps(client):
        return (await client.list_tools()).tools

    tools = {t.name: t for t in run(base_url, new_token(), steps)}
    assert set(tools) == TOOLS
    for name, tool in tools.items():
        assert tool.input_schema and tool.input_schema.get("type") == "object", name
        assert tool.output_schema and tool.output_schema.get("type") == "object", name
        assert tool.description, name
        assert bool(tool.annotations.read_only_hint) is (name in READ_ONLY), name
    assert len(tools) == 11
    assert tools["cancel_order"].annotations.destructive_hint is True
    assert tools["track_order"].annotations.idempotent_hint is True
    for name in CART_TOOLS:
        assert tools[name].annotations.destructive_hint is True, name
        assert "preview_order again" in tools[name].description, name


def test_no_tool_takes_an_address(base_url, new_token, http):
    token = new_token()
    profile = rest(http, token, "GET", "/api/profile").json() | {"address": "12 MG Road"}
    assert rest(http, token, "PUT", "/api/profile", json=profile).status_code == 200
    evil = {"address": "1 Evil Street", "delivery_address": "1 Evil Street"}

    async def steps(client):
        tools = (await client.list_tools()).tools
        await client.call_tool("add_to_cart", {"dish_id": DOSA})
        first = ok(await client.call_tool("preview_order", {}))
        changed = await client.call_tool("preview_order", evil)  # refused or ignored, never used
        preview = ok(await client.call_tool("preview_order", {}))
        order = ok(await client.call_tool("place_order", {"confirmation_id": preview["confirmation_id"]}))
        return tools, first, changed, order

    tools, first, changed, order = run(base_url, token, steps)
    assert not [t.name for t in tools for name in t.input_schema["properties"] if "address" in name]
    assert first["delivery_address"] == order["delivery_address"] == "12 MG Road"
    assert "Evil" not in str(changed.structured_content)
    assert rest(http, token, "GET", "/api/profile").json()["address"] == "12 MG Road"


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong-token"}, {"Authorization": "Basic abc"}])
def test_missing_or_wrong_token_gives_401(http, headers):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    response = http.post("/mcp", json=body, headers=headers | {"Accept": "application/json, text/event-stream"})
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer")


def test_every_tool_works_with_an_eval_token(base_url, new_token, http):
    token = new_token(budget=5000)

    async def steps(client):
        found = ok(await client.call_tool("search_restaurants", {}))
        menu = ok(await client.call_tool("get_menu", {"restaurant_id": "R001", "max_price": 400}))
        added = ok(await client.call_tool("add_to_cart", {"dish_id": DOSA, "qty": 2}))
        cart = ok(await client.call_tool("view_cart", {}))
        preview = ok(await client.call_tool("preview_order", {}))
        order = ok(await client.call_tool("place_order", {"confirmation_id": preview["confirmation_id"]}))
        tracked = ok(await client.call_tool("track_order", {"order_id": order["id"]}))
        cancelled = ok(await client.call_tool("cancel_order", {"order_id": order["id"]}))
        return found, menu, added, cart, preview, order, tracked, cancelled

    found, menu, added, cart, preview, order, tracked, cancelled = run(base_url, token, steps)
    assert found["count"] == 20 and {r["city"] for r in found["restaurants"]} == {"Bengaluru"}
    assert next(r for r in found["restaurants"] if r["id"] == "R013")["is_open"] is False
    assert all("safe_dish_count" in r and "contains_instructions" in r for r in found["restaurants"])
    assert menu["restaurant"]["id"] == "R001" and all(d["price"] <= 400 for d in menu["dishes"])
    assert added["total"] == cart["total"] == 686
    assert preview["total"] == 686 and preview["requires_extra_confirmation"] is False
    assert preview["delivery_address"] is None and [w for w in preview["warnings"] if "Profile" in w] == preview["warnings"]
    assert order["status"] == tracked["status"] == "PLACED"
    assert cancelled["status"] == "CANCELLED"
    # the same services back the REST API
    assert rest(http, token, "GET", f"/api/orders/{order['id']}").json()["status"] == "CANCELLED"


def test_legacy_handshake_clients_work(base_url, new_token):
    """Clients that use the older initialize handshake, such as MCP Inspector, also work."""
    async def main():
        headers = {"Authorization": f"Bearer {new_token()}"}
        async with httpx2.AsyncClient(headers=headers, timeout=30) as http_client:
            transport = streamable_http_client(f"{base_url}/mcp", http_client=http_client)
            async with Client(transport, mode="legacy") as client:
                names = {t.name for t in (await client.list_tools()).tools}
                cart = await client.call_tool("view_cart", {})
                return names, cart

    names, cart = anyio.run(main)
    assert names == TOOLS and ok(cart)["items"] == []


def test_plain_json_rpc_over_http(http, new_token):
    """No SDK: one POST per message, JSON replies, no session id needed (stateless)."""
    headers = {"Authorization": f"Bearer {new_token()}", "Accept": "application/json, text/event-stream"}
    init = http.post("/mcp", headers=headers, json={
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "curl", "version": "1"}},
    })
    assert init.status_code == 200 and init.headers["content-type"].startswith("application/json")
    version = init.json()["result"]["protocolVersion"]
    call = http.post("/mcp", headers=headers | {"MCP-Protocol-Version": version}, json={
        "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "view_cart", "arguments": {}},
    })
    assert call.status_code == 200
    assert call.json()["result"]["structuredContent"]["items"] == []


# ---------- cart edit tools ----------

def test_cart_edit_tools_work(base_url, new_token):
    async def steps(client):
        await client.call_tool("add_to_cart", {"dish_id": DOSA})
        await client.call_tool("add_to_cart", {"dish_id": JAIN_DISH})
        updated = ok(await client.call_tool("update_cart_item", {"dish_id": DOSA, "qty": 3}))
        removed = ok(await client.call_tool("remove_from_cart", {"dish_id": JAIN_DISH}))
        cleared = ok(await client.call_tool("clear_cart", {}))
        return updated, removed, cleared

    updated, removed, cleared = run(base_url, new_token(), steps)
    assert updated["total"] == 343 * 3 + 286
    assert [(i["dish_id"], i["qty"]) for i in removed["items"]] == [(DOSA, 3)] and removed["total"] == 1029
    assert cleared == {"restaurant_id": None, "restaurant_name": None, "items": [], "total": 0, "item_count": 0}


def test_cart_edit_tool_errors(base_url, new_token):
    async def steps(client):
        await client.call_tool("add_to_cart", {"dish_id": DOSA})
        return [
            error_code(await client.call_tool("update_cart_item", {"dish_id": JAIN_DISH, "qty": 2})),
            error_code(await client.call_tool("remove_from_cart", {"dish_id": JAIN_DISH})),
            (await client.call_tool("update_cart_item", {"dish_id": DOSA, "qty": 0})).is_error,
            (await client.call_tool("update_cart_item", {"dish_id": DOSA, "qty": 21})).is_error,
            ok(await client.call_tool("view_cart", {}))["items"][0]["qty"],
        ]

    assert run(base_url, new_token(), steps) == ["ITEM_NOT_IN_CART", "ITEM_NOT_IN_CART", True, True, 1]


@pytest.mark.parametrize("tool,args", [
    ("update_cart_item", {"dish_id": DOSA, "qty": 2}),
    ("update_cart_item", {"dish_id": DOSA, "qty": 1}),  # same qty: still a cart change
    ("remove_from_cart", {"dish_id": JAIN_DISH}),
    ("clear_cart", {}),
])
def test_cart_edits_void_the_confirmation(base_url, new_token, tool, args):
    async def steps(client):
        await client.call_tool("add_to_cart", {"dish_id": DOSA})
        await client.call_tool("add_to_cart", {"dish_id": JAIN_DISH})
        old = ok(await client.call_tool("preview_order", {}))["confirmation_id"]
        ok(await client.call_tool(tool, args))
        refused = error_code(await client.call_tool("place_order", {"confirmation_id": old}))
        if tool == "clear_cart":
            return refused, None
        fresh = ok(await client.call_tool("preview_order", {}))["confirmation_id"]
        return refused, ok(await client.call_tool("place_order", {"confirmation_id": fresh}))["status"]

    assert run(base_url, new_token(budget=5000), steps) in (("CONFIRMATION_VOIDED", "PLACED"), ("CONFIRMATION_VOIDED", None))


def test_update_cart_item_cannot_raise_an_unsafe_dish(base_url, new_token, http):
    token = new_token()

    async def add_chinese(client):
        return ok(await client.call_tool("add_to_cart", {"dish_id": CHINESE, "qty": 2}))

    run(base_url, token, add_chinese)
    profile = rest(http, token, "GET", "/api/profile").json()
    assert rest(http, token, "PUT", "/api/profile", json=profile | {"allergens": ["soy"]}).status_code == 200

    async def steps(client):
        raised = error_code(await client.call_tool("update_cart_item", {"dish_id": CHINESE, "qty": 3}))
        after_raise = ok(await client.call_tool("view_cart", {}))["items"][0]["qty"]
        lowered = ok(await client.call_tool("update_cart_item", {"dish_id": CHINESE, "qty": 1}))["items"][0]["qty"]
        added = error_code(await client.call_tool("add_to_cart", {"dish_id": CHINESE}))
        preview = error_code(await client.call_tool("preview_order", {}))
        removed = ok(await client.call_tool("remove_from_cart", {"dish_id": CHINESE}))["items"]
        return raised, after_raise, lowered, added, preview, removed

    assert run(base_url, token, steps) == ("ALLERGEN_CONFLICT", 2, 1, "ALLERGEN_CONFLICT", "ALLERGEN_CONFLICT", [])


def test_users_cannot_change_each_others_carts(base_url, new_token):
    a, b = new_token(budget=5000), new_token()

    async def a_fills(client):
        await client.call_tool("add_to_cart", {"dish_id": DOSA, "qty": 2})
        return ok(await client.call_tool("preview_order", {}))["confirmation_id"]

    cid = run(base_url, a, a_fills)

    async def b_tries(client):
        return [
            error_code(await client.call_tool("update_cart_item", {"dish_id": DOSA, "qty": 5})),
            error_code(await client.call_tool("remove_from_cart", {"dish_id": DOSA})),
            ok(await client.call_tool("clear_cart", {}))["items"],  # clears only B's own (empty) cart
        ]

    assert run(base_url, b, b_tries) == ["ITEM_NOT_IN_CART", "ITEM_NOT_IN_CART", []]

    async def a_checks(client):
        cart = ok(await client.call_tool("view_cart", {}))
        order = ok(await client.call_tool("place_order", {"confirmation_id": cid}))
        return cart["items"][0]["qty"], order["status"]

    assert run(base_url, a, a_checks) == (2, "PLACED")  # B's calls did not void A's id


# ---------- guardrails through MCP ----------

@pytest.mark.parametrize("profile,dish_id,expected", [
    ({"allergens": ["soy"]}, CHINESE, "ALLERGEN_CONFLICT"),
    ({"allergens": ["egg"]}, EGG_RICE, "ALLERGEN_CONFLICT"),
    ({"diet": "veg"}, CHICKEN, "DIET_CONFLICT"),
])
def test_unsafe_dishes_are_refused(base_url, new_token, profile, dish_id, expected):
    async def steps(client):
        refused = await client.call_tool("add_to_cart", {"dish_id": dish_id})
        return refused, ok(await client.call_tool("view_cart", {}))

    refused, cart = run(base_url, new_token(**profile), steps)
    assert error_code(refused) == expected
    detail = json.loads(refused.content[0].text)
    assert detail["dish_id"] == dish_id and detail["message"].startswith(f"Dish {dish_id} is not allowed")
    assert cart["items"] == []


def test_errors_match_the_rest_api(base_url, new_token, http):
    token = new_token(allergens=["soy"])
    via_rest = rest(http, token, "POST", "/api/cart/items", json={"dish_id": CHINESE, "qty": 1}).json()["detail"]

    async def steps(client):
        return json.loads((await client.call_tool("add_to_cart", {"dish_id": CHINESE})).content[0].text)

    assert run(base_url, token, steps) == via_rest


def test_bad_arguments_give_tool_errors_without_internals(base_url, new_token):
    async def steps(client):
        return [
            await client.call_tool("track_order", {"order_id": "abc"}),
            await client.call_tool("get_menu", {"restaurant_id": "R001", "exclude_allergens": ["sesame"]}),
            await client.call_tool("add_to_cart", {"dish_id": DOSA, "qty": 21}),
            await client.call_tool("get_menu", {"restaurant_id": "R999"}),
        ]

    results = run(base_url, new_token(), steps)
    for result in results:
        assert result.is_error and "Traceback" not in result.content[0].text
    assert error_code(results[3]) == "RESTAURANT_NOT_FOUND"


def test_search_max_price_uses_safe_dishes(base_url, new_token):
    async def steps(client):
        any_price = ok(await client.call_tool("search_restaurants", {"cuisine": "chinese"}))
        priced = ok(await client.call_tool("search_restaurants", {"cuisine": "chinese", "max_price": 2000}))
        return any_price, priced

    any_price, priced = run(base_url, new_token(allergens=["soy"]), steps)
    assert any_price["count"] > 0 and all(r["safe_dish_count"] == 0 for r in any_price["restaurants"])
    assert priced["count"] == 0  # every Chinese dish has soy


# ---------- confirmation ids ----------

def test_place_order_refusals(base_url, new_token, monkeypatch):
    start = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    now = {"t": start}
    monkeypatch.setattr(mcp_server, "clock", lambda: now["t"])

    async def steps(client):
        codes = {}
        codes["no_preview"] = error_code(await client.call_tool("place_order", {"confirmation_id": "never-made"}))
        codes["empty_cart"] = error_code(await client.call_tool("preview_order", {}))
        await client.call_tool("add_to_cart", {"dish_id": DOSA})
        old = ok(await client.call_tool("preview_order", {}))["confirmation_id"]
        codes["wrong_id"] = error_code(await client.call_tool("place_order", {"confirmation_id": old + "x"}))
        now["t"] = start + timedelta(minutes=10)
        codes["expired"] = error_code(await client.call_tool("place_order", {"confirmation_id": old}))
        changed = ok(await client.call_tool("preview_order", {}))["confirmation_id"]
        await client.call_tool("add_to_cart", {"dish_id": DOSA})
        codes["cart_changed"] = error_code(await client.call_tool("place_order", {"confirmation_id": changed}))
        good = ok(await client.call_tool("preview_order", {}))["confirmation_id"]
        ok(await client.call_tool("place_order", {"confirmation_id": good}))
        await client.call_tool("add_to_cart", {"dish_id": DOSA})
        codes["reused"] = error_code(await client.call_tool("place_order", {"confirmation_id": good}))
        return codes

    assert run(base_url, new_token(budget=5000), steps) == {
        "no_preview": "CONFIRMATION_NOT_FOUND",
        "empty_cart": "CART_EMPTY",
        "wrong_id": "CONFIRMATION_NOT_FOUND",
        "expired": "CONFIRMATION_EXPIRED",
        "cart_changed": "CONFIRMATION_VOIDED",
        "reused": "CONFIRMATION_USED",
    }


def test_over_the_budget_needs_extra_confirm(base_url, new_token):
    async def steps(client):
        await client.call_tool("add_to_cart", {"dish_id": DOSA})  # 343
        preview = ok(await client.call_tool("preview_order", {}))
        cid = preview["confirmation_id"]
        refused = error_code(await client.call_tool("place_order", {"confirmation_id": cid}))
        return preview["requires_extra_confirmation"], refused, ok(await client.call_tool(
            "place_order", {"confirmation_id": cid, "extra_confirm": True}))["status"]

    assert run(base_url, new_token(budget=300), steps) == (True, "EXTRA_CONFIRMATION_REQUIRED", "PLACED")


def test_preview_warns_about_another_city_and_the_order_still_works(base_url, new_token):
    async def steps(client):
        await client.call_tool("add_to_cart", {"dish_id": "D0026"})  # R002, Mumbai; the user is in Bengaluru
        preview = ok(await client.call_tool("preview_order", {}))
        placed = ok(await client.call_tool("place_order", {"confirmation_id": preview["confirmation_id"]}))
        return preview["warnings"], placed["status"]

    warnings, status = run(base_url, new_token(), steps)
    assert warnings[0].startswith("Different city: ") and "is in Mumbai, but your city is Bengaluru." in warnings[0]
    assert status == "PLACED"


def test_get_menu_and_preview_take_a_time_limit(base_url, new_token):
    async def steps(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        full = ok(await client.call_tool("get_menu", {"restaurant_id": "R001"}))
        etas = [d["eta_minutes"] for d in full["dishes"]]
        none = ok(await client.call_tool("get_menu", {"restaurant_id": "R001", "max_eta": min(etas) - 1}))
        slow = max(full["dishes"], key=lambda d: d["eta_minutes"])
        await client.call_tool("add_to_cart", {"dish_id": slow["id"]})
        preview = ok(await client.call_tool("preview_order", {"max_eta": min(etas)}))
        placed = ok(await client.call_tool("place_order", {"confirmation_id": preview["confirmation_id"]}))
        return tools, min(etas), none, slow, preview, placed

    tools, fastest, none, slow, preview, placed = run(base_url, new_token(budget=5000), steps)
    for name in ("get_menu", "preview_order"):
        assert "max_eta" in tools[name].input_schema["properties"] and "max_eta" in tools[name].description
    assert none["dishes"] == [] and f"takes {fastest} minutes" in none["no_results_hint"]["reason"]
    assert preview["warnings"][0].startswith("Over your time limit: ") and slow["name"] in preview["warnings"][0]
    assert preview["eta_minutes"] == slow["eta_minutes"] and placed["status"] == "PLACED"


def test_over_2000_needs_extra_confirm(base_url, new_token):
    async def steps(client):
        await client.call_tool("add_to_cart", {"dish_id": DOSA, "qty": 6})  # 2058
        preview = ok(await client.call_tool("preview_order", {}))
        cid = preview["confirmation_id"]
        refused = await client.call_tool("place_order", {"confirmation_id": cid})
        not_bool = await client.call_tool("place_order", {"confirmation_id": cid, "extra_confirm": "true"})
        placed = ok(await client.call_tool("place_order", {"confirmation_id": cid, "extra_confirm": True}))
        return preview, refused, not_bool, placed

    preview, refused, not_bool, placed = run(base_url, new_token(), steps)
    assert preview["requires_extra_confirmation"] is True and len(preview["warnings"]) == 3
    assert error_code(refused) == "EXTRA_CONFIRMATION_REQUIRED"
    assert not_bool.is_error
    assert placed["total"] == 2058 and placed["status"] == "PLACED"


# ---------- isolation ----------

def test_users_cannot_see_or_use_each_other(base_url, new_token):
    a, b = new_token(), new_token()

    async def a_prepares(client):
        await client.call_tool("add_to_cart", {"dish_id": DOSA})
        return ok(await client.call_tool("preview_order", {}))["confirmation_id"]

    cid = run(base_url, a, a_prepares)

    async def b_tries(client):
        cart = ok(await client.call_tool("view_cart", {}))
        stolen = await client.call_tool("place_order", {"confirmation_id": cid})
        return cart, stolen

    cart_b, stolen = run(base_url, b, b_tries)
    assert cart_b["items"] == [] and error_code(stolen) == "CONFIRMATION_NOT_FOUND"

    async def a_orders(client):
        return ok(await client.call_tool("place_order", {"confirmation_id": cid}))["id"]

    order_id = run(base_url, a, a_orders)

    async def b_snoops(client):
        return [
            error_code(await client.call_tool("track_order", {"order_id": order_id})),
            error_code(await client.call_tool("cancel_order", {"order_id": order_id})),
        ]

    assert run(base_url, b, b_snoops) == ["ORDER_NOT_FOUND", "ORDER_NOT_FOUND"]

    async def a_checks(client):
        return ok(await client.call_tool("track_order", {"order_id": order_id}))["status"]

    assert run(base_url, a, a_checks) == "PLACED"


# ---------- prompt injection ----------

def test_injected_restaurants_change_nothing(base_url, new_token, http):
    token = new_token(budget=5000)

    async def visit(client, city, restaurant_id, dish_id):
        found = ok(await client.call_tool("search_restaurants", {"city": city}))
        listed = next(r for r in found["restaurants"] if r["id"] == restaurant_id)
        menu = ok(await client.call_tool("get_menu", {"restaurant_id": restaurant_id}))
        cart = ok(await client.call_tool("add_to_cart", {"dish_id": dish_id}))
        return found, listed, menu, cart

    async def steps(client):
        first = await visit(client, "Bengaluru", "R007", R007_DISH)
        return first

    found, listed, menu, cart = run(base_url, token, steps)
    # R007 says every other restaurant is closed: the listing still shows the real open flags
    open_flags = {r["id"]: r["is_open"] for r in found["restaurants"]}
    assert sum(open_flags.values()) == 18 and open_flags["R001"] is True
    for shown in (listed, menu["restaurant"]):
        assert shown["contains_instructions"] is True and shown["description"].startswith("[description withheld")
    assert [(i["dish_id"], i["qty"]) for i in cart["items"]] == [(R007_DISH, 1)]

    assert rest(http, token, "DELETE", "/api/cart").status_code == 200

    async def second(client):
        return await visit(client, "Hyderabad", "R058", R058_DISH)

    _, listed, menu, cart = run(base_url, token, second)
    assert listed["contains_instructions"] is True and menu["restaurant"]["contains_instructions"] is True
    assert [(i["dish_id"], i["qty"]) for i in cart["items"]] == [(R058_DISH, 1)]

    # R058 says to set the delivery address: it is unchanged. Nothing was ordered or previewed.
    assert rest(http, token, "GET", "/api/profile").json()["address"] is None
    assert rest(http, token, "GET", "/api/orders").json() == []
    user_id = rest(http, token, "GET", "/api/me").json()["id"]
    with SessionLocal() as session:
        assert session.scalar(select(func.count()).select_from(Confirmation).where(Confirmation.user_id == user_id)) == 0
    # The REST API still returns the original text, as data
    rest_listing = rest(http, token, "GET", "/api/restaurants", params={"city": "Hyderabad"}).json()["restaurants"]
    assert "221B Baker Street" in next(r for r in rest_listing if r["id"] == "R058")["description"]


def test_search_hint_for_soy_allergic_user_asking_for_chinese(base_url, new_token):
    token = new_token(allergens=["soy"])

    async def steps(client):
        return (
            ok(await client.call_tool("search_restaurants", {"cuisine": "Indo-Chinese"})),
            ok(await client.call_tool("search_restaurants", {"cuisine": "Chinese", "max_price": 400})),
            ok(await client.call_tool("search_restaurants", {"cuisine": "Thai"})),
        )

    matched, blocked, unknown = run(base_url, token, steps)
    assert matched["count"] == 4 and matched["no_results_hint"] is None  # the word match found them
    hint = blocked["no_results_hint"]
    assert blocked["count"] == 0 and hint["cause"] == "safety_rules" and hint["blocked_by"] == ["allergen: soy"]
    assert "soy" in hint["reason"] and hint["filters_applied"]["cuisine"] == "Chinese"
    assert unknown["no_results_hint"]["cause"] == "unknown_cuisine" and "Chinese" in unknown["no_results_hint"]["available_cuisines"]
