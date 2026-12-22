"""Database connection."""

import ssl

from sqlalchemy import URL, make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def to_asyncpg_url(neon_url: str) -> URL:
    """Turn the string Neon gives us into one the asyncpg driver accepts.

    asyncpg doesn't understand sslmode or channel_binding, so we remove them.
    Encryption is still on: create_engine passes an SSL context instead.
    """
    url = make_url(neon_url.strip())
    return url.set(drivername="postgresql+asyncpg").difference_update_query(["sslmode", "channel_binding"])


def create_engine(neon_url: str) -> AsyncEngine:
    return create_async_engine(
        to_asyncpg_url(neon_url),
        connect_args={"ssl": ssl.create_default_context(), "timeout": 15},
        pool_size=5,
        max_overflow=5,
        # Neon sleeps after 5 idle minutes and drops its connections. Test each
        # one before use, and replace any older than 4 minutes.
        pool_pre_ping=True,
        pool_recycle=240,
    )
