"""POST /api/eval/token: the examiners' tests call this to get a fresh user."""

from datetime import timedelta

from fastapi import APIRouter, Request

from app.deps import Db
from app.schemas import EvalProfile, TokenOut
from app.services.rate_limit import RateLimit, client_address
from app.services.users import add_cart, add_user, issue_token

router = APIRouter(prefix="/api")

DEFAULT_CITY = "Bengaluru"
TOKEN_LENGTH = timedelta(days=30)

# Generous on purpose: a whole test run may arrive from one address.
eval_limit = RateLimit(limit=120, seconds=60)


@router.post("/eval/token")
async def create_eval_token(body: EvalProfile, request: Request, db: Db) -> TokenOut:
    eval_limit.check(client_address(request))
    city = body.city or DEFAULT_CITY
    user = add_user(
        db,
        name="Test user",
        address=f"City centre, {city}",
        city=city,
        diet=body.diet,
        allergens=body.allergens,
        budget=body.budget,
    )
    await add_cart(db, user)
    token = await issue_token(db, user.id, "test", TOKEN_LENGTH)
    await db.commit()
    return TokenOut(token=token)
