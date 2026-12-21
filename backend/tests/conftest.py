"""Shared test setup. Each test deletes the users that it creates, and no others."""

import socket
import threading
import time
import uuid

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import delete, event

from app.db import SessionLocal
from app.main import app
from app.models import User


@pytest.fixture(autouse=True)
def delete_created_users():
    created: list[int] = []

    def remember(mapper, connection, user):
        created.append(user.id)

    event.listen(User, "after_insert", remember)
    try:
        yield
    finally:
        event.remove(User, "after_insert", remember)
        if created:
            with SessionLocal() as session, session.begin():
                session.execute(delete(User).where(User.id.in_(created)))  # profiles go too


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def new_email():
    return lambda: f"test-{uuid.uuid4().hex}@example.com"


@pytest.fixture(scope="module")
def live_url():
    """The app on a real local port, for tests that need HTTP (MCP client, chat agent).
    A module that uses it must not use the TestClient fixture: each app lifespan starts its own
    MCP session manager, and two must not run at the same time."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)
