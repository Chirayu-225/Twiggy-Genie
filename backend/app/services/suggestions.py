"""Dish suggestions from the time in India and the weather. No LLM: fixed rules and a sort.

Only dishes that pass the same checks as add_to_cart can appear: allergens, diet and an open
restaurant. add_to_cart runs them again when the user adds a dish.
"""

from datetime import datetime, timedelta, timezone

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities import city_centre
from app.guardrails import dish_problems, restaurant_problem
from app.models import Dish, Restaurant, User
from app.services.common import load_profile
from app.weather import Weather

INDIA = timezone(timedelta(hours=5, minutes=30))  # India has one time zone and no daylight saving
COUNT = 6
PER_RESTAURANT = 2
HOT_C, COLD_C = 32, 18

# (first hour, name, title, cuisines that fit)
MEALS = (
    (5, "breakfast", "Good for breakfast", {"South Indian", "Healthy"}),
    (11, "lunch", "Good for lunch", {"North Indian", "Biryani", "South Indian"}),
    (16, "snack", "Good for an evening snack", {"Street Food", "Desserts"}),
    (19, "dinner", "Good for dinner", {"North Indian", "Biryani", "Chinese", "Seafood"}),
    (23, "late", "Good for late night", {"Street Food", "Desserts", "Healthy"}),
)


class SuggestedDish(BaseModel):
    dish_id: str
    name: str
    price: int
    rating: float
    spice_level: int
    restaurant_id: str
    restaurant_name: str
    cuisine: str


class Centre(BaseModel):
    """Of the user's city, not of the user: the browser asks for the weather there."""

    latitude: float
    longitude: float


class SuggestionsOut(BaseModel):
    meal: str
    title: str
    centre: Centre
    weather: Weather | None
    weather_note: str | None  # why the weather changed the list
    dishes: list[SuggestedDish]


def meal_at(now: datetime) -> tuple[str, str, set[str]]:
    hour = now.astimezone(INDIA).hour
    _, name, title, cuisines = next((m for m in reversed(MEALS) if hour >= m[0]), MEALS[-1])  # before 5: still late
    return name, title, cuisines


def weather_fit(weather: Weather | None) -> tuple[str | None, set[str], range]:
    """(note, cuisines that fit, spice levels that fit)."""
    if weather is None:
        return None, set(), range(0)
    if weather.condition in ("rain", "snow"):
        return "Hot snacks and spicy food for the rain", {"Street Food", "Chinese", "South Indian"}, range(2, 6)
    if weather.temperature_c >= HOT_C:
        return "Light and mild food for the heat", {"Healthy", "Desserts"}, range(0, 2)
    if weather.temperature_c <= COLD_C:
        return "Warm and spicy food for the cold", {"North Indian", "Biryani", "Chinese"}, range(2, 6)
    return None, set(), range(0)


def suggest(session: Session, user: User, now: datetime, weather: Weather | None) -> SuggestionsOut:
    """The weather comes from the client: it changes the score and the note, never which dishes are allowed."""
    latitude, longitude = city_centre(session, user.city)
    profile = load_profile(session, user)
    meal, title, meal_cuisines = meal_at(now)
    note, weather_cuisines, spice = weather_fit(weather)
    query = (select(Dish, Restaurant).join(Restaurant, Restaurant.id == Dish.restaurant_id)
             .where(Restaurant.city == user.city, Dish.price <= profile.default_budget))
    fits = []
    for dish, restaurant in session.execute(query):
        if restaurant_problem(restaurant.is_open) or dish_problems(dish, profile.diet, profile.allergens):
            continue
        score = (2 * (restaurant.cuisine in meal_cuisines) + (restaurant.cuisine in weather_cuisines)
                 + (dish.spice_level in spice))
        fits.append((-score, -dish.rating, dish.id, dish, restaurant))
    chosen, names, used = [], set(), {}
    for *_, dish, restaurant in sorted(fits, key=lambda f: f[:3]):
        base = dish.name.split(" (")[0]  # "Masala Dosa (Large)" and "Masala Dosa (Combo)" are one idea
        if base in names or used.get(restaurant.id, 0) >= PER_RESTAURANT:
            continue
        names.add(base)
        used[restaurant.id] = used.get(restaurant.id, 0) + 1
        chosen.append(SuggestedDish(
            dish_id=dish.id, name=dish.name, price=dish.price, rating=dish.rating, spice_level=dish.spice_level,
            restaurant_id=restaurant.id, restaurant_name=restaurant.name, cuisine=restaurant.cuisine))
        if len(chosen) == COUNT:
            break
    return SuggestionsOut(meal=meal, title=title, weather=weather,
                          centre=Centre(latitude=round(latitude, 2), longitude=round(longitude, 2)), weather_note=note, dishes=chosen)
