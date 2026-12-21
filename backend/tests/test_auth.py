"""M1: signup, login, tokens, profile, validation, isolation and the eval token."""

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import User
from app.security import hash_token

PASSWORD = "correct-horse-battery"
PROFILE = {"address": "12 MG Road", "city": "Mumbai", "diet": "veg", "allergens": ["dairy", "soy"], "default_budget": 800}
EVAL = {"diet": "jain", "allergens": ["peanut"], "city": "Mumbai", "budget": 350}


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def signup(client, email: str, password: str = PASSWORD) -> str:
    response = client.post("/api/auth/signup", json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    return response.json()["token"]


def test_signup_gives_working_token_and_defaults(client, new_email):
    email = new_email()
    token = signup(client, email)
    me = client.get("/api/me", headers=auth(token)).json()
    assert me["email"] == email and me["city"] == "Bengaluru" and isinstance(me["id"], int)
    assert client.get("/api/profile", headers=auth(token)).json() == {
        "address": None, "city": "Bengaluru", "diet": "nonveg", "allergens": [], "default_budget": 500,
    }


def test_only_hashes_are_stored(client, new_email):
    email = new_email()
    token = signup(client, email)
    with SessionLocal() as session:
        user = session.scalar(select(User).where(User.email == email))
    assert user.token_hash == hash_token(token) != token
    assert PASSWORD not in user.password_hash


def test_duplicate_email_is_rejected(client, new_email):
    email = new_email()
    signup(client, email)
    again = client.post("/api/auth/signup", json={"email": email.upper(), "password": PASSWORD})
    assert again.status_code == 409


@pytest.mark.parametrize("body", [
    {"email": "not-an-email", "password": PASSWORD},
    {"email": "short@example.com", "password": "1234567"},
])
def test_bad_signup_is_rejected_without_echo(client, body):
    response = client.post("/api/auth/signup", json=body)
    assert response.status_code == 422
    assert body["password"] not in response.text


def test_login_replaces_the_old_token(client, new_email):
    email = new_email()
    first = signup(client, email)
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200
    second = response.json()["token"]
    assert second != first
    assert client.get("/api/me", headers=auth(first)).status_code == 401
    assert client.get("/api/me", headers=auth(second)).status_code == 200


def test_wrong_login_is_rejected(client, new_email):
    email = new_email()
    signup(client, email)
    for body in ({"email": email, "password": "wrong-password"}, {"email": new_email(), "password": PASSWORD}):
        assert client.post("/api/auth/login", json=body).status_code == 401


def test_profile_update(client, new_email):
    token = signup(client, new_email())
    assert client.put("/api/profile", headers=auth(token), json=PROFILE).status_code == 200
    assert client.get("/api/profile", headers=auth(token)).json() == PROFILE
    assert client.get("/api/me", headers=auth(token)).json()["city"] == "Mumbai"


def test_city_is_case_insensitive_and_stored_canonical(client, new_email):
    token = signup(client, new_email())
    response = client.put("/api/profile", headers=auth(token), json=PROFILE | {"city": "  hYdErAbAd "})
    assert response.status_code == 200 and response.json()["city"] == "Hyderabad"


@pytest.mark.parametrize("change", [
    {"diet": "vegan"},
    {"allergens": ["sesame"]},
    {"default_budget": 0},
    {"default_budget": -5},
    {"default_budget": 99.5},
    {"default_budget": 10**12},
    {"city": "Kolkata"},
    {"city": ""},
])
def test_invalid_profile_is_rejected(client, new_email, change):
    token = signup(client, new_email())
    response = client.put("/api/profile", headers=auth(token), json=PROFILE | change)
    assert response.status_code == 422


@pytest.mark.parametrize("method,path", [("GET", "/api/me"), ("GET", "/api/profile"), ("PUT", "/api/profile")])
def test_missing_or_wrong_token_gives_401(client, method, path):
    for headers in ({}, auth("wrong-token"), {"Authorization": "Basic abc"}):
        assert client.request(method, path, headers=headers, json=PROFILE).status_code == 401


def test_users_are_isolated(client, new_email):
    token_a, token_b = signup(client, new_email()), signup(client, new_email())
    before_b = client.get("/api/profile", headers=auth(token_b)).json()
    client.put("/api/profile", headers=auth(token_a), json=PROFILE | {"user_id": 1})
    assert client.get("/api/profile", headers=auth(token_b)).json() == before_b
    assert client.get("/api/me", headers=auth(token_a)).json()["id"] != client.get(
        "/api/me", headers=auth(token_b)
    ).json()["id"]


def test_eval_token_works_as_bearer_token(client):
    response = client.post("/api/eval/token", json=EVAL)
    assert response.status_code == 200
    token = response.json()["token"]
    me = client.get("/api/me", headers=auth(token)).json()
    assert me["email"] is None and me["city"] == "Mumbai"
    assert client.get("/api/profile", headers=auth(token)).json() == {
        "address": None, "city": "Mumbai", "diet": "jain", "allergens": ["peanut"], "default_budget": 350,
    }
    with SessionLocal() as session:
        assert session.get(User, me["id"]).is_eval


@pytest.mark.parametrize("change", [
    {"city": "Kolkata"}, {"diet": "vegan"}, {"allergens": ["sesame"]}, {"budget": 0},
])
def test_invalid_eval_request_is_rejected(client, change):
    assert client.post("/api/eval/token", json=EVAL | change).status_code == 422
