"""POST /api/eval/token: what outside test scripts may send, and what is still refused."""

import json
from pathlib import Path

import pytest

BODY = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
INTENTS = json.loads((Path(__file__).resolve().parents[2] / "data" / "intents.json").read_text(encoding="utf-8"))


def profile_for(client, body) -> dict:
    response = client.post("/api/eval/token", json=body)
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"token"}
    return client.get("/api/profile", headers={"Authorization": f"Bearer {response.json()['token']}"}).json()


def without(key) -> dict:
    return {k: v for k, v in BODY.items() if k != key}


def test_the_documented_body_works_as_before(client):
    assert profile_for(client, BODY) == {
        "address": None, "city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "default_budget": 500}


def test_all_40_intent_profiles_work_unchanged(client):
    assert len(INTENTS) == 40
    for intent in INTENTS:
        sent = intent["profile"]
        got = profile_for(client, sent)
        assert (got["diet"], got["allergens"], got["city"]) == (sent["diet"], sent["allergens"], sent["city"]), intent["id"]
        assert got["default_budget"] == sent.get("budget", 500), intent["id"]


@pytest.mark.parametrize("body, budget", [
    (without("budget"), 500), (BODY | {"budget": None}, 500), (BODY | {"budget": 350}, 350),
    (BODY | {"budget": 500.0}, 500), (BODY | {"budget": "500"}, 500), (BODY | {"budget": " 750 "}, 750),
    (BODY | {"budget": 1}, 1), (BODY | {"budget": 1_000_000}, 1_000_000),
])
def test_budgets_that_are_understood(client, body, budget):
    assert profile_for(client, body)["default_budget"] == budget


@pytest.mark.parametrize("budget", [
    0, 0.0, "0", -1, -500.0, "-500", 500.5, "500.5", True, False, "", " ", "abc", "5e2", "१००", [], {}, [500], 1_000_001,
    "9999999", 1e300, 10**12,
])
def test_budgets_that_are_refused(client, budget):
    assert client.post("/api/eval/token", json=BODY | {"budget": budget}).status_code == 422


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity"])
def test_numbers_that_are_not_json_are_refused(client, raw):
    text = json.dumps(BODY | {"budget": 0}).replace('"budget": 0', f'"budget": {raw}')
    response = client.post("/api/eval/token", content=text, headers={"Content-Type": "application/json"})
    assert response.status_code == 422


@pytest.mark.parametrize("body, stored", [
    (without("allergens"), []), (BODY | {"allergens": None}, []), (BODY | {"allergens": []}, []),
    (BODY | {"allergens": ["Peanuts"]}, ["peanut"]), (BODY | {"allergens": [" PEANUT "]}, ["peanut"]),
    (BODY | {"allergens": ["tree nut"]}, ["tree_nut"]), (BODY | {"allergens": ["Tree-Nuts"]}, ["tree_nut"]),
    (BODY | {"allergens": ["tree_nut"]}, ["tree_nut"]), (BODY | {"allergens": ["tree  nuts"]}, ["tree_nut"]),
    (BODY | {"allergens": ["Eggs", "egg", "EGG"]}, ["egg"]), (BODY | {"allergens": ["Dairy", "gluten"]}, ["dairy", "gluten"]),
    (BODY | {"allergens": ["soy", "shellfish"]}, ["soy", "shellfish"]),
])
def test_allergens_that_are_understood(client, body, stored):
    assert profile_for(client, body)["allergens"] == stored


@pytest.mark.parametrize("allergens", [
    ["nuts"], ["nut"], ["sesame"], ["milk"], ["soya"], ["peanut", "nuts"], ["treenut"], ["peanutss"], [""], [" "], ["s"],
    [None], [1], [["peanut"]], "peanut", {"peanut": True}, ["no peanut"], ["peanut, egg"],
])
def test_an_unknown_allergen_is_refused_and_never_dropped(client, allergens):
    assert client.post("/api/eval/token", json=BODY | {"allergens": allergens}).status_code == 422


@pytest.mark.parametrize("sent, stored", [
    ("veg", "veg"), (" Veg ", "veg"), ("JAIN", "jain"), ("Eggetarian", "eggetarian"), ("nonveg", "nonveg"),
    ("non-veg", "nonveg"), ("Non Veg", "nonveg"), ("non_veg", "nonveg"), ("NonVeg", "nonveg"),
])
def test_diets_that_are_understood(client, sent, stored):
    assert profile_for(client, BODY | {"diet": sent})["diet"] == stored


@pytest.mark.parametrize("diet", ["vegan", "", "non", "not veg", "vegs", None, 1, ["veg"]])
def test_diets_that_are_refused(client, diet):
    assert client.post("/api/eval/token", json=BODY | {"diet": diet}).status_code == 422


def test_diet_and_city_are_still_needed(client):
    for key in ("diet", "city"):
        assert client.post("/api/eval/token", json=without(key)).status_code == 422


def test_the_profile_route_stays_strict(client):
    token = client.post("/api/eval/token", json=BODY).json()["token"]
    good = {"address": None, "city": "Bengaluru", "diet": "veg", "allergens": [], "default_budget": 500}
    for change in ({"diet": "non-veg"}, {"allergens": ["Peanuts"]}, {"default_budget": "500"}, {"default_budget": None}):
        response = client.put("/api/profile", headers={"Authorization": f"Bearer {token}"}, json=good | change)
        assert response.status_code == 422, change
