"""Neon can miss the first connection after it has slept."""

import asyncpg
import pytest
from sqlalchemy import text

from app import db
from app.routers import ordering
from tests.conftest import TEST_DATABASE_URL
from tests.test_genie import ai, talk  # noqa: F401  (fixtures)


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


def connections_in_use():
    return db.get_engine().pool.checkedout()


def test_a_chat_holds_no_connection_while_the_ai_is_thinking(talk, ai, monkeypatch):  # noqa: F811
    in_use, answer = [], ai.ask

    async def watched(messages, tools):
        in_use.append(connections_in_use())
        async for part in answer(messages, tools):
            yield part

    monkeypatch.setattr(ai, "ask", watched)
    talk().say("hello", "Hi!")
    assert in_use == [0]


def test_a_tracked_order_holds_no_connection_between_checks(shopper, monkeypatch):
    user = shopper()
    user.add("D0001")
    order_id = user.place(user.preview()["confirmation_id"]).json()["order"]["order_id"]
    in_use = []

    async def watched_sleep(seconds):
        in_use.append(connections_in_use())
        # Finish the order, so the stream ends.
        async with db.new_session() as session:
            await ordering.orders.cancel_order(session, user_id_of[0], order_id)

    async def find_owner():
        async with db.new_session() as session:
            return await session.scalar(text(f"select user_id from orders where id = {order_id}"))

    user_id_of = [user.client.portal.call(find_owner)]
    monkeypatch.setattr(ordering.asyncio, "sleep", watched_sleep)
    assert "CANCELLED" in user.get(f"/orders/{order_id}/events").text
    assert in_use == [0]
