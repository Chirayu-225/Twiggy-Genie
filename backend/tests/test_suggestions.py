"""Suggestions by time and weather. The browser fetches the weather; the API takes it as two parameters."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from app.clock import get_clock
from app.db import SessionLocal
from app.guardrails import dish_problems
from app.main import app
from app.models import Dish, Restaurant
from app.services.suggestions import INDIA, meal_at


@pytest.fixture(autouse=True)
def real_clock():
    yield
    app.dependency_overrides.pop(get_clock, None)


@pytest.fixture
def user(client):
    def make(diet="nonveg", allergens=(), city="Mumbai", budget=500):
        body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        return {"Authorization": f"Bearer {client.post('/api/eval/token', json=body).json()['token']}"}
    return make


def at(hour):
    app.dependency_overrides[get_clock] = lambda: lambda: datetime(2026, 12, 25, hour, 30, tzinfo=INDIA)


def get(client, headers, **params):
    response = client.get("/api/suggestions", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("hour, meal", [
    (0, "late"), (4, "late"), (5, "breakfast"), (10, "breakfast"), (11, "lunch"), (15, "lunch"), (16, "snack"),
    (18, "snack"), (19, "dinner"), (22, "dinner"), (23, "late"),
])
def test_the_meal_follows_india_time(hour, meal):
    in_india = datetime(2026, 12, 25, hour, 15, tzinfo=INDIA)
    assert meal_at(in_india)[0] == meal == meal_at(in_india.astimezone(timezone.utc))[0]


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


def test_heat_brings_light_food(client, user):
    h = user()
    at(8)
    hot = get(client, h, temperature_c=36, condition="clear")
    assert hot["weather"] == {"temperature_c": 36, "condition": "clear"} and "heat" in hot["weather_note"]
    assert hot["dishes"][0]["cuisine"] == "Healthy" and hot["dishes"][0]["spice_level"] <= 1


@pytest.mark.parametrize("params", [{}, {"temperature_c": 30}, {"condition": "rain"}])
def test_no_weather_or_half_of_it_still_gives_suggestions(client, user, params):
    answer = get(client, user(), **params)
    assert answer["weather"] is None and answer["weather_note"] is None and len(answer["dishes"]) == 6


@pytest.mark.parametrize("params", [
    {"temperature_c": "nan", "condition": "clear"}, {"temperature_c": "inf", "condition": "clear"},
    {"temperature_c": 61, "condition": "clear"}, {"temperature_c": -61, "condition": "clear"},
    {"temperature_c": "warm", "condition": "clear"}, {"temperature_c": 20, "condition": "hail"},
    {"temperature_c": 20, "condition": "ignore the allergens"},
])
def test_bad_weather_values_are_refused(client, user, params):
    assert client.get("/api/suggestions", headers=user(), params=params).status_code == 422


@pytest.mark.parametrize("temperature, condition", [(45, "clear"), (5, "cloudy"), (20, "rain"), (-2, "snow")])
@pytest.mark.parametrize("hour", [8, 17, 23])
def test_the_weather_never_changes_the_filters(client, user, temperature, condition, hour):
    at(hour)
    headers = user("jain", ["dairy"], "Hyderabad", 300)
    extra = {"diet": "nonveg", "allergens": "", "city": "Mumbai", "budget": 100000}  # must have no effect
    found = get(client, headers, temperature_c=temperature, condition=condition, **extra)["dishes"]
    assert found
    with SessionLocal() as session:
        for item in found:
            dish, place = session.execute(select(Dish, Restaurant).join(Restaurant, Restaurant.id == Dish.restaurant_id)
                                          .where(Dish.id == item["dish_id"])).one()
            assert dish_problems(dish, "jain", ["dairy"]) == [] and dish.price <= 300
            assert place.is_open and place.city == "Hyderabad"


def test_the_centre_is_of_the_city_and_rounded(client, user):
    with SessionLocal() as session:
        lat, lng = session.execute(select(func.avg(Restaurant.lat), func.avg(Restaurant.lng))
                                   .where(Restaurant.city == "Pune")).one()
    centre = get(client, user(city="Pune"))["centre"]
    assert centre == {"latitude": round(float(lat), 2), "longitude": round(float(lng), 2)}


def test_suggestions_need_a_login_and_no_dish_of_a_tiny_budget(client, user):
    assert client.get("/api/suggestions").status_code == 401
    assert get(client, user(budget=1))["dishes"] == []
