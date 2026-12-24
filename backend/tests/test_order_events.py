"""G3: GET /api/orders/{id}/events over real HTTP."""

import json
import threading
import time

import httpx2
import pytest

from app.clock import get_clock, utc_now
from app.config import settings
from app.db import engine
from app.main import app
from app.routes import orders as route

DOSA = "D0001"


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(route, "CHECK_SECONDS", 0.05)
    monkeypatch.setattr(settings, "sim_stage_seconds", 3600)  # nothing moves unless a test wants it
    yield
    app.dependency_overrides.pop(get_clock, None)


@pytest.fixture
def http(live_url):
    with httpx2.Client(base_url=live_url, timeout=20) as client:
        yield client


@pytest.fixture
def user(http):
    def make():
        body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 5000}
        return {"Authorization": f"Bearer {http.post('/api/eval/token', json=body).json()['token']}"}
    return make


@pytest.fixture
def order(http):
    def make(headers):
        assert http.post("/api/cart/items", headers=headers, json={"dish_id": DOSA}).status_code == 200
        confirmation = http.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
        return http.post("/api/orders", headers=headers, json={"confirmation_id": confirmation}).json()
    return make


def blocks(response):
    """Each event block of an open stream, as (event name or "comment", data)."""
    lines = []
    for line in response.iter_lines():
        if line:
            lines.append(line)
            continue
        if lines[0].startswith(":"):
            yield "comment", None
        else:
            fields = dict(part.split(": ", 1) for part in lines)
            yield fields["event"], json.loads(fields["data"])
        lines = []


def test_the_order_comes_at_once_and_then_every_change_until_it_is_delivered(http, user, order, monkeypatch):
    monkeypatch.setattr(settings, "sim_stage_seconds", 0.3)
    h = user()
    placed = order(h)
    with http.stream("GET", f"/api/orders/{placed['id']}/events", headers=h) as response:
        assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache" and response.headers["x-accel-buffering"] == "no"
        got = list(blocks(response))  # ends by itself
    assert {name for name, _ in got} == {"order"}
    statuses = [data["status"] for _, data in got]
    flow = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert statuses == flow[flow.index(statuses[0]):] and len(statuses) >= 4  # each status once
    assert got[-1][1] == http.get(f"/api/orders/{placed['id']}", headers=h).json()  # the same object as the REST route


def test_a_cancel_from_another_place_ends_the_stream(http, user, order):
    h = user()
    placed = order(h)
    with http.stream("GET", f"/api/orders/{placed['id']}/events", headers=h) as response:
        stream = blocks(response)
        assert next(stream)[1]["status"] == "PLACED"
        assert http.post(f"/api/orders/{placed['id']}/cancel", headers=h).status_code == 200
        assert [(name, data["status"]) for name, data in stream] == [("order", "CANCELLED")]


def test_a_finished_order_gives_one_event(http, user, order):
    h = user()
    placed = order(h)
    http.post(f"/api/orders/{placed['id']}/cancel", headers=h)
    response = http.get(f"/api/orders/{placed['id']}/events", headers=h)
    assert response.text.count("event: order") == 1 and '"CANCELLED"' in response.text


def test_the_stream_ends_after_the_time_limit_and_keeps_the_line_alive(http, user, order, monkeypatch):
    assert route.MAX_STREAM_SECONDS == 900
    monkeypatch.setattr(route, "MAX_STREAM_SECONDS", 0.6)
    monkeypatch.setattr(route, "KEEP_ALIVE_SECONDS", 0.1)
    h = user()
    with http.stream("GET", f"/api/orders/{order(h)['id']}/events", headers=h) as response:
        names = [name for name, _ in blocks(response)]
    assert names[0] == "order" and set(names[1:]) == {"comment"} and len(names) >= 3


def test_only_the_owner_can_read_the_stream(http, user, order):
    h = user()
    url = f"/api/orders/{order(h)['id']}/events"
    other = http.get(url, headers=user())
    assert other.status_code == 404 and other.json()["detail"]["code"] == "ORDER_NOT_FOUND"
    assert http.get("/api/orders/999999999/events", headers=h).status_code == 404
    for headers in ({}, {"Authorization": "Bearer wrong"}):
        assert http.get(url, headers=headers).status_code == 401


def test_waiting_streams_hold_no_database_connection(http, live_url, user, order, monkeypatch):
    """12 open streams, more than the pool of 7, and other requests still answer at once."""
    monkeypatch.setattr(route, "CHECK_SECONDS", 0.8)
    h = user()
    url = f"/api/orders/{order(h)['id']}/events"
    looks = {"n": 0}
    real = route.service.get_order
    monkeypatch.setattr(route.service, "get_order", lambda *a: looks.update(n=looks["n"] + 1) or real(*a))
    client = httpx2.Client(base_url=live_url, timeout=20)
    streams = [client.stream("GET", url, headers=h) for _ in range(12)]
    try:
        # keep every generator: a generator that is thrown away closes its stream
        open_streams = [blocks(stream.__enter__()) for stream in streams]
        assert [next(events)[0] for events in open_streams] == ["order"] * 12
        time.sleep(0.2)
        assert engine.pool.checkedout() == 0
        time.sleep(1)
        assert looks["n"] > 12  # all streams are still open and look at the order again
        started = time.monotonic()
        assert http.get("/api/orders", headers=h).status_code == 200 and time.monotonic() - started < 2
    finally:
        for stream in streams:
            stream.__exit__(None, None, None)
        client.close()


def test_the_checks_stop_when_the_browser_leaves(http, user, order):
    looks = {"n": 0}

    def counting_clock():
        looks["n"] += 1
        return utc_now()

    app.dependency_overrides[get_clock] = lambda: counting_clock
    h = user()
    url = f"/api/orders/{order(h)['id']}/events"
    with http.stream("GET", url, headers=h) as response:
        stream = blocks(response)
        next(stream)
        time.sleep(0.6)
    time.sleep(0.4)
    after = looks["n"]
    assert after > 4
    time.sleep(0.5)
    assert looks["n"] == after


def test_a_new_login_ends_the_stream_of_the_old_token(http, user, order, new_email):
    login = {"email": new_email(), "password": "stream-password-1"}
    h = {"Authorization": f"Bearer {http.post('/api/auth/signup', json=login).json()['token']}"}
    placed = order(h)
    with http.stream("GET", f"/api/orders/{placed['id']}/events", headers=h) as response:
        stream = blocks(response)
        next(stream)
        threading.Thread(target=lambda: httpx2.post(f"{http.base_url}/api/auth/login", json=login)).start()
        assert list(stream) == []
