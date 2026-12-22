"""Sign up, log in, log out and MCP tokens."""

from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.deps import SESSION_COOKIE, CurrentUser, Db, PeopleOnly, request_token
from app.models import Token, User
from app.schemas import LogIn, Profile, SignUp, TokenOut
from app.services.rate_limit import RateLimit, client_address
from app.services.security import hash_password, password_matches
from app.services.users import add_cart, add_user, delete_token, issue_token

router = APIRouter(prefix="/api")

SESSION_LENGTH = timedelta(days=30)
MCP_TOKEN_LENGTH = timedelta(days=90)

signup_limit = RateLimit(limit=20, seconds=60)
guest_limit = RateLimit(limit=60, seconds=60)  # many judges may share one address
login_limit = RateLimit(limit=10, seconds=60)
# The address can be faked by calling Render directly, so the account itself is limited too.
account_limit = RateLimit(limit=30, seconds=60)


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_LENGTH.total_seconds()),
        httponly=True,  # page scripts can't read it, so a script bug can't steal it
        secure=True,  # only sent over https (browsers also allow localhost)
        samesite="lax",  # other websites can't make requests as this user
    )


@router.post("/auth/signup", status_code=201)
async def sign_up(body: SignUp, request: Request, response: Response, db: Db) -> Profile:
    signup_limit.check(client_address(request))
    fields = body.model_dump(exclude={"password"})
    user = add_user(db, password_hash=await hash_password(body.password), **fields)
    try:
        await add_cart(db, user)
        token = await issue_token(db, user.id, "session", SESSION_LENGTH)
        await db.commit()
    except IntegrityError:
        # The database decides, so two sign-ups at the same moment can't both win.
        raise HTTPException(409, "This email already has an account.")
    set_session_cookie(response, token)
    return Profile.model_validate(user)


@router.post("/auth/guest", status_code=201)
async def try_as_guest(request: Request, response: Response, db: Db) -> Profile:
    """An account without an email, so anyone can try Genie with one click."""
    guest_limit.check(client_address(request))
    user = add_user(db, name="Guest", address="City centre", city="Bengaluru", diet="veg", allergens=[], budget=None)
    await add_cart(db, user)
    token = await issue_token(db, user.id, "session", SESSION_LENGTH)
    await db.commit()
    set_session_cookie(response, token)
    return Profile.model_validate(user)


@router.post("/auth/login")
async def log_in(body: LogIn, request: Request, response: Response, db: Db) -> Profile:
    login_limit.check(f"{client_address(request)} {body.email}")
    account_limit.check(body.email)
    user = await db.scalar(select(User).where(User.email == body.email))
    if not await password_matches(user.password_hash if user else None, body.password):
        raise HTTPException(401, "Wrong email or password.")
    token = await issue_token(db, user.id, "session", SESSION_LENGTH)
    await db.commit()
    set_session_cookie(response, token)
    return Profile.model_validate(user)


@router.post("/auth/logout", status_code=204)
async def log_out(request: Request, response: Response, db: Db) -> None:
    token = request_token(request)
    if token:
        await delete_token(db, token)
        await db.commit()
    response.delete_cookie(SESSION_COOKIE, httponly=True, secure=True, samesite="lax")


@router.post("/mcp-token", dependencies=[PeopleOnly])
async def create_mcp_token(user: CurrentUser, db: Db) -> TokenOut:
    """Make a token for Claude, Cursor and so on. It replaces the previous one."""
    await db.execute(delete(Token).where(Token.user_id == user.id, Token.kind == "mcp"))
    token = await issue_token(db, user.id, "mcp", MCP_TOKEN_LENGTH)
    await db.commit()
    return TokenOut(token=token)
