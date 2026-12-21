"""Create or reset the 4 demo users. Safe to run again. DEMO ACCOUNTS ONLY.

Run from the backend folder: python scripts/create_demo_users.py

A reset sets the password, city and profile back to the values below, empties the cart and
signs out old sessions (new token). Orders and chats are kept.
"""

import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.cities import canonical_city, city_centre  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.eta import haversine_km  # noqa: E402
from app.models import Cart, Profile, Restaurant, User  # noqa: E402
from app.security import hash_password, hash_token, new_token  # noqa: E402
from app.users import create_user  # noqa: E402

PASSWORD = "TwiggyDemo-2026"
BUDGET = 500

# Coordinates for wanted cities that may be missing from the data, to find the nearest one.
COORDINATES = {"Ahmedabad": (23.0225, 72.5714)}


@dataclass
class DemoUser:
    email: str
    diet: str
    allergens: list[str]
    wanted_city: str


DEMO_USERS = [
    DemoUser("demo.veg@twiggy.test", "veg", ["peanut"], "Mumbai"),
    DemoUser("demo.jain@twiggy.test", "jain", [], "Ahmedabad"),
    DemoUser("demo.nonveg@twiggy.test", "nonveg", ["soy"], "Bengaluru"),
    DemoUser("demo.egg@twiggy.test", "eggetarian", ["egg"], "Hyderabad"),
]


def pick_city(session: Session, wanted: str) -> str:
    """The city itself if the data has it, else the nearest city that the data has."""
    found = canonical_city(session, wanted)
    if found:
        return found
    lat, lng = COORDINATES[wanted]
    cities = sorted(session.scalars(select(Restaurant.city).distinct()))
    return min(cities, key=lambda c: haversine_km(lat, lng, *city_centre(session, c)))


def upsert(session: Session, demo: DemoUser, city: str, password: str) -> str:
    """Create the user, or reset it. Returns 'created' or 'reset'."""
    user = session.scalar(select(User).where(User.email == demo.email))
    if user is None:
        create_user(session, email=demo.email, password_hash=hash_password(password), city=city,
                    diet=demo.diet, allergens=demo.allergens, budget=BUDGET)
        return "created"
    user.password_hash = hash_password(password)
    user.token_hash = hash_token(new_token())  # old sessions end
    user.city = city
    profile = session.scalars(select(Profile).where(Profile.user_id == user.id)).one()
    profile.diet, profile.allergens, profile.default_budget, profile.address = demo.diet, demo.allergens, BUDGET, None
    session.execute(delete(Cart).where(Cart.user_id == user.id))
    return "reset"


def main(users: list[DemoUser] = DEMO_USERS, password: str = PASSWORD) -> list[tuple[str, str, str, str]]:
    rows = []
    with SessionLocal() as session, session.begin():
        for demo in users:
            city = pick_city(session, demo.wanted_city)
            action = upsert(session, demo, city, password)
            allergens = ", ".join(demo.allergens) or "none"
            note = "" if city == demo.wanted_city else f" (nearest to {demo.wanted_city})"
            rows.append((demo.email, f"{demo.diet}, allergens: {allergens}", city + note, action))
    return rows


if __name__ == "__main__":
    result = main()
    print("Demo accounts only. Password for all:", PASSWORD)
    for email, profile, city, action in result:
        print(f"  {email:28} {profile:32} {city:32} {action}")
