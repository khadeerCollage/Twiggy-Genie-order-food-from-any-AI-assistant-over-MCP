"""Database connection."""

import asyncio
import ssl
from collections.abc import AsyncIterator
from functools import lru_cache

import asyncpg
from sqlalchemy import URL, make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.config import settings


def to_asyncpg_url(neon_url: str) -> URL:
    """Turn the string Neon gives us into one the asyncpg driver accepts.

    asyncpg doesn't understand sslmode or channel_binding, so we remove them.
    Encryption is still on: create_engine passes an SSL context instead.
    """
    url = make_url(neon_url.strip())
    return url.set(drivername="postgresql+asyncpg").difference_update_query(["sslmode", "channel_binding"])


CONNECT_ATTEMPTS = 3
CONNECT_TIMEOUT = 8  # seconds for each attempt
CONNECT_ERRORS = (OSError, asyncpg.CannotConnectNowError)  # OSError includes TimeoutError


def create_engine(neon_url: str) -> AsyncEngine:
    url = to_asyncpg_url(neon_url)
    # Only the tests' private local database says sslmode=disable.
    no_ssl = make_url(neon_url.strip()).query.get("sslmode") == "disable"
    options = {
        "host": url.host,
        "port": url.port or 5432,
        "user": url.username,
        "password": url.password,
        "database": url.database,
        "ssl": False if no_ssl else ssl.create_default_context(),
        "timeout": CONNECT_TIMEOUT,
    }

    async def connect() -> asyncpg.Connection:
        """Neon sleeps when idle, and the first connection after that can fail. Try again."""
        for attempt in range(1, CONNECT_ATTEMPTS + 1):
            try:
                return await asyncpg.connect(**options)
            except CONNECT_ERRORS:
                if attempt == CONNECT_ATTEMPTS:
                    raise
                await asyncio.sleep(0.5)

    return create_async_engine(
        url,
        async_creator=connect,
        pool_size=5,
        max_overflow=5,
        # Neon also drops idle connections when it sleeps. Test each one before
        # use, and replace any older than 4 minutes.
        pool_pre_ping=True,
        pool_recycle=240,
    )


@lru_cache
def get_engine() -> AsyncEngine:
    """One engine for the whole app, created the first time it is needed."""
    return create_engine(settings.database_url)


def new_session() -> AsyncSession:
    # expire_on_commit=False: we can still read an object after saving it.
    return AsyncSession(get_engine(), expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency. Anything not committed is rolled back at the end."""
    async with new_session() as db:
        yield db
