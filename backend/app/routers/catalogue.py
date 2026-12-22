"""Search and menus for the website."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.deps import CurrentUser, Db
from app.schemas import Id, MenuResult, SearchResult, Suggestions
from app.services import catalogue, suggestions
from app.services.normalise import Diet, normalise_allergens

router = APIRouter(prefix="/api")


@router.get("/restaurants")
async def search_restaurants(
    user: CurrentUser,
    db: Db,
    query: Annotated[str | None, Query(max_length=100)] = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    diet: Diet | None = None,
    avoid_allergens: Annotated[str, Query(max_length=500, description="With commas between them")] = "",
    sort_by: catalogue.SortBy = "rating",
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> SearchResult:
    try:
        allergens = normalise_allergens(avoid_allergens)
    except ValueError as error:
        raise HTTPException(422, str(error))
    return await catalogue.search(
        db,
        user.id,
        query=query,
        cuisine=cuisine,
        veg_only=veg_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        max_spice=max_spice,
        diet=diet,
        avoid_allergens=allergens,
        sort_by=sort_by,
        limit=limit,
    )


@router.get("/restaurants/{restaurant_id}/menu")
async def read_menu(restaurant_id: Id, user: CurrentUser, db: Db) -> MenuResult:
    return await catalogue.get_menu(db, user.id, restaurant_id)


@router.get("/suggestions")
async def read_suggestions(user: CurrentUser, db: Db) -> Suggestions:
    return await suggestions.suggest(db, user.id)
