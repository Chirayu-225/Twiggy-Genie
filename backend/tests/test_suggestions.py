"""Suggestions by time and weather. No real weather request: a mock transport or a fixed value."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app import weather
from app.clock import get_clock
from app.db import SessionLocal
from app.guardrails import dish_problems
from app.main import app
from app.models import Dish, Restaurant
from app.services.suggestions import INDIA, meal_at
from app.weather import Weather


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    weather._cache.clear()

    def refuse(*args, **kwargs):
        raise httpx.ConnectError("no network in tests")

    monkeypatch.setattr(weather, "fetch", refuse)
    yield
    weather._cache.clear()
    app.dependency_overrides.pop(get_clock, None)


@pytest.fixture
def user(client):
    def make(diet="nonveg", allergens=(), city="Mumbai", budget=500):
        body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        return {"Authorization": f"Bearer {client.post('/api/eval/token', json=body).json()['token']}"}
    return make


def at(hour):
    app.dependency_overrides[get_clock] = lambda: lambda: datetime(2026, 12, 25, hour, 30, tzinfo=INDIA)


def get(client, headers):
    response = client.get("/api/suggestions", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("hour, meal", [
    (0, "late"), (4, "late"), (5, "breakfast"), (10, "breakfast"), (11, "lunch"), (15, "lunch"), (16, "snack"),
    (18, "snack"), (19, "dinner"), (22, "dinner"), (23, "late"),
])
def test_the_meal_follows_india_time(hour, meal):
    in_india = datetime(2026, 12, 25, hour, 15, tzinfo=INDIA)
    assert meal_at(in_india)[0] == meal == meal_at(in_india.astimezone(timezone.utc))[0]


@pytest.mark.parametrize("code, word", [(0, "clear"), (1, "clear"), (3, "cloudy"), (45, "cloudy"), (51, "rain"), (63, "rain"),
                                        (73, "snow"), (81, "rain"), (86, "snow"), (95, "rain")])
def test_weather_codes(code, word):
    assert weather.condition(code) == word


@pytest.mark.parametrize("diet, allergens", [
    ("veg", ["peanut"]), ("jain", ["dairy"]), ("eggetarian", ["egg", "gluten"]), ("nonveg", ["soy", "shellfish"]),
])
@pytest.mark.parametrize("hour", [8, 13, 17, 20, 23])
def test_every_suggestion_is_safe_open_in_the_city_and_within_the_budget(client, user, diet, allergens, hour):
    at(hour)
    found = get(client, user(diet, allergens, "Hyderabad", 400))["dishes"]
    assert 0 < len(found) <= 6
    with SessionLocal() as session:
        for item in found:
            dish, place = session.execute(select(Dish, Restaurant).join(Restaurant, Restaurant.id == Dish.restaurant_id)
                                          .where(Dish.id == item["dish_id"])).one()
            assert dish_problems(dish, diet, allergens) == [] and place.is_open and place.city == "Hyderabad"
            assert dish.price <= 400


def test_the_same_dish_name_and_restaurant_do_not_repeat(client, user):
    found = get(client, user())["dishes"]
    names = [d["name"].split(" (")[0] for d in found]
    assert len(set(names)) == len(names) == 6
    assert max([d["restaurant_id"] for d in found].count(d["restaurant_id"]) for d in found) <= 2


def test_time_changes_the_list(client, user):
    """The best fits come first. Other cuisines fill the list when few restaurants fit."""
    h = user()
    at(8)
    assert get(client, h)["dishes"][0]["cuisine"] in {"South Indian", "Healthy"}
    at(17)
    evening = [d["cuisine"] for d in get(client, h)["dishes"]]
    fits = [c in {"Street Food", "Desserts"} for c in evening]
    assert fits[0] and fits == sorted(fits, reverse=True)


def test_heat_brings_light_food(client, user, monkeypatch):
    h = user()
    at(8)
    monkeypatch.setattr(weather, "fetch", lambda lat, lng: Weather(temperature_c=36, condition="clear"))
    hot = get(client, h)
    assert hot["weather"] == {"temperature_c": 36, "condition": "clear"} and "heat" in hot["weather_note"]
    assert hot["dishes"][0]["cuisine"] == "Healthy" and hot["dishes"][0]["spice_level"] <= 1


def test_no_weather_still_gives_suggestions(client, user):
    answer = get(client, user())
    assert answer["weather"] is None and answer["weather_note"] is None and len(answer["dishes"]) == 6


def test_the_weather_and_its_failure_are_kept_for_a_while(monkeypatch):
    calls, now = [], {"t": 0.0}

    def fetch(lat, lng):
        calls.append(lat)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow")
        return Weather(temperature_c=20, condition="cloudy")

    monkeypatch.setattr(weather, "fetch", fetch)

    def ask():
        return weather.city_weather("Pune", (18.5, 73.8), clock=lambda: now["t"])

    assert ask() is None and ask() is None and len(calls) == 1
    now["t"] = weather.KEEP_FAILURE_SECONDS + 1
    assert ask().temperature_c == 20 and ask().condition == "cloudy" and len(calls) == 2
    now["t"] += weather.KEEP_SECONDS + 1
    ask()
    assert len(calls) == 3


def test_suggestions_need_a_login_and_no_dish_of_a_tiny_budget(client, user):
    assert client.get("/api/suggestions").status_code == 401
    assert get(client, user(budget=1))["dishes"] == []


def test_fetch_reads_the_reply_and_sends_only_a_rounded_city_centre():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"current": {"temperature_2m": 27.4, "weather_code": 61}})

    got = REAL_FETCH(19.07612, 72.87771, httpx.MockTransport(handler))
    assert got == Weather(temperature_c=27.4, condition="rain")
    assert seen == [{"latitude": "19.08", "longitude": "72.88", "current": "temperature_2m,weather_code"}]
    with pytest.raises(httpx.HTTPStatusError):
        REAL_FETCH(1, 1, httpx.MockTransport(lambda r: httpx.Response(500)))


REAL_FETCH = weather.fetch  # taken at import, before the fixture replaces it
assert timedelta(hours=5, minutes=30) == INDIA.utcoffset(None)
