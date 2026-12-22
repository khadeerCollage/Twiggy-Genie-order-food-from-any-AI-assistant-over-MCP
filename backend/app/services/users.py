"""Create users, give out tokens and find the user behind a token."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Cart, Token, User
from app.services.normalise import CITY_CENTRES
from app.services.security import hash_token, new_token


def add_user(db: AsyncSession, *, city: str, **fields) -> User:
    """Add a user and their one cart. The caller commits."""
    lat, lng = CITY_CENTRES[city]
    user = User(city=city, lat=lat, lng=lng, **fields)
    db.add(user)
    return user


async def add_cart(db: AsyncSession, user: User) -> None:
    # Created now and never deleted, so placing an order always has a row to lock.
    await db.flush()  # gives the user an id
    db.add(Cart(user_id=user.id))


async def issue_token(db: AsyncSession, user_id: int, kind: str, valid_for: timedelta) -> str:
    """Save a token's hash and return the token itself. It can't be shown again."""
    token = new_token()
    expires_at = datetime.now(timezone.utc) + valid_for
    db.add(Token(token_hash=hash_token(token), user_id=user_id, kind=kind, expires_at=expires_at))
    return token


async def find_user_by_token(db: AsyncSession, token: str) -> User | None:
    query = (
        select(User)
        .join(Token)
        .where(Token.token_hash == hash_token(token), Token.expires_at > datetime.now(timezone.utc))
    )
    return await db.scalar(query)


async def token_kind(db: AsyncSession, token: str) -> str | None:
    return await db.scalar(select(Token.kind).where(Token.token_hash == hash_token(token)))


async def delete_token(db: AsyncSession, token: str) -> None:
    await db.execute(delete(Token).where(Token.token_hash == hash_token(token)))


async def update_profile(db: AsyncSession, user: User, changes: dict) -> None:
    """Save profile changes and cancel any preview made with the old profile."""
    for field, value in changes.items():
        setattr(user, field, value)
    if "city" in changes:
        user.lat, user.lng = CITY_CENTRES[user.city]
    await db.execute(update(Cart).where(Cart.user_id == user.id).values(version=Cart.version + 1))
