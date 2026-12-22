"""/health asks the database, and answers 503 fast when that fails."""

import time

import pytest
from sqlalchemy import create_engine

from app import health


def test_ok_for_get_and_head(client):
    assert (client.get("/health").status_code, client.get("/health").json()) == (200, {"status": "ok"})
    assert client.head("/health").status_code == 200


def test_503_without_details_when_the_database_is_down(client, monkeypatch, caplog):
    dead = create_engine("postgresql+psycopg://someone:secret-word@127.0.0.1:1/db", connect_args={"connect_timeout": 1})
    monkeypatch.setattr(health, "engine", dead)
    response = client.get("/health")
    assert response.status_code == 503 and response.json() == {"status": "database unavailable"}
    assert "secret-word" not in caplog.text and "127.0.0.1" not in response.text


def test_a_database_that_hangs_gives_503_before_render_gives_up(client, monkeypatch):
    monkeypatch.setattr(health, "LIMIT_SECONDS", 0.2)
    monkeypatch.setattr(health, "ask_database", lambda: time.sleep(1.5))
    started = time.monotonic()
    assert client.get("/health").status_code == 503
    assert time.monotonic() - started < 1.0


def test_the_default_limit_is_below_renders_five_seconds():
    assert health.LIMIT_SECONDS < 5


@pytest.mark.parametrize("path", ["/health/", "/health/extra"])
def test_other_health_paths_are_not_pages(client, path):
    assert "text/html" not in client.get(path).headers["content-type"]
