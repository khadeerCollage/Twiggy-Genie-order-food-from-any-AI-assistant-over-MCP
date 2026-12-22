"""Neon can miss the first connection after it has slept."""

import asyncpg
import pytest
from sqlalchemy import text

from app import db
from tests.conftest import TEST_DATABASE_URL


def connect_after(client, monkeypatch, failures):
    real, calls = asyncpg.connect, []

    async def flaky(**options):
        calls.append(1)
        if len(calls) <= failures:
            raise TimeoutError
        return await real(**options)

    async def no_wait(seconds):
        pass

    monkeypatch.setattr(db.asyncpg, "connect", flaky)
    monkeypatch.setattr(db.asyncio, "sleep", no_wait)

    async def query():
        engine = db.create_engine(TEST_DATABASE_URL)
        try:
            async with engine.connect() as connection:
                return await connection.scalar(text("select 1"))
        finally:
            await engine.dispose()

    return client.portal.call(query)


def test_two_failed_connections_are_retried(client, monkeypatch):
    assert connect_after(client, monkeypatch, failures=2) == 1


def test_three_failures_give_up(client, monkeypatch):
    with pytest.raises(TimeoutError):
        connect_after(client, monkeypatch, failures=3)


def test_the_user_sees_a_clear_message(client, monkeypatch):
    def broken():
        raise TimeoutError

    monkeypatch.setattr(db, "new_session", broken)
    response = client.get("/api/profile", headers={"Authorization": "Bearer x"})
    assert response.status_code == 503
    assert "try again" in response.json()["detail"]
