"""Shared test setup. Each test deletes the users that it creates, and no others."""

import uuid

import pytest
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
