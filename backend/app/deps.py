"""Who is making this request?"""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import User
from app.services.users import find_user_by_token, token_kind

SESSION_COOKIE = "twiggy_session"

# scope="function" gives the connection back when the route returns. The default
# waits until the whole response is sent, so every live stream (a chat, a tracked
# order) would hold one of our 10 connections for minutes.
Db = Annotated[AsyncSession, Depends(get_db, scope="function")]


def request_token(request: Request) -> str | None:
    """A bearer token if there is one, otherwise the website's login cookie."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token:
        return token.strip()
    return request.cookies.get(SESSION_COOKIE)


async def current_user(request: Request, db: Db) -> User:
    token = request_token(request)
    user = await find_user_by_token(db, token) if token else None
    if user is None:
        raise HTTPException(401, "Please log in.")
    return user


# Every private route takes this, so the user always comes from the token and
# never from an id that the client sends.
CurrentUser = Annotated[User, Depends(current_user)]


async def refuse_assistants(request: Request, db: Db) -> None:
    """Assistants can order, but only a person may loosen the food rules.

    Otherwise an AI that can read its own token could switch off an allergy here,
    although no MCP tool lets it.
    """
    token = request_token(request)
    if token and await token_kind(db, token) == "mcp":
        raise HTTPException(403, "An assistant's token can't change this. Please do it on the website.")


PeopleOnly = Depends(refuse_assistants)
