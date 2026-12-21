"""The demo users script, run with test emails so real demo accounts are never touched."""

import uuid

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import User
from scripts.create_demo_users import DEMO_USERS, DemoUser, main


def test_creates_then_resets_without_duplicates(client):
    tag = uuid.uuid4().hex[:8]
    users = [DemoUser(f"{tag}-{d.email}", d.diet, d.allergens, d.wanted_city) for d in DEMO_USERS]
    first = main(users, password="first-password")
    assert [r[3] for r in first] == ["created"] * 4
    jain_city = first[1][2]
    assert jain_city.startswith("Mumbai") and "nearest to Ahmedabad" in jain_city  # no Ahmedabad in the data

    token = client.post("/api/auth/login", json={"email": users[0].email, "password": "first-password"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    menu = client.get("/api/restaurants/R002/menu", headers=headers).json()["dishes"]
    safe = next(d["id"] for d in menu if d["safe_for_user"])
    assert client.post("/api/cart/items", headers=headers, json={"dish_id": safe}).status_code == 200
    client.put("/api/profile", headers=headers, json={"address": "x", "city": "Delhi", "diet": "nonveg",
                                                       "allergens": [], "default_budget": 900})

    second = main(users, password="second-password")
    assert [r[3] for r in second] == ["reset"] * 4
    with SessionLocal() as session:
        count = session.scalar(select(func.count()).select_from(User).where(User.email.startswith(tag)))
    assert count == 4
    assert client.get("/api/me", headers=headers).status_code == 401  # old session ended
    login = client.post("/api/auth/login", json={"email": users[0].email, "password": "second-password"})
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    assert client.get("/api/profile", headers=headers).json() == {
        "address": None, "city": "Mumbai", "diet": "veg", "allergens": ["peanut"], "default_budget": 500,
    }
    assert client.get("/api/cart", headers=headers).json()["items"] == []
