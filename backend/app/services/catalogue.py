"""Search restaurants and dishes, and show a menu."""

from collections.abc import Callable
from difflib import get_close_matches
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Cart, Dish, Restaurant, User
from app.schemas import DishOut, MenuDish, MenuResult, RestaurantHit, RestaurantOut, SearchResult
from app.services.errors import Refusal
from app.services.eta import eta_minutes
from app.services.guardrails import FoodRules, allergen_problem, diet_problem, problems_with, strictest
from app.services.normalise import words_of

CUISINES = ("Biryani", "Chinese", "Desserts", "Healthy", "North Indian", "Seafood", "South Indian", "Street Food")
DISHES_PER_RESTAURANT = 3

SortBy = Literal["rating", "price", "eta"]
Row = tuple[Dish, Restaurant]


def restaurant_fields(restaurant: Restaurant) -> dict:
    """The only place a restaurant is turned into output.

    The stored description is never used: 8 of them carry hidden instructions
    for AI models. We write our own from fields that can't contain any.
    """
    return {
        "restaurant_id": restaurant.id,
        "name": restaurant.name,
        "cuisine": restaurant.cuisine,
        "description": f"{restaurant.cuisine} restaurant in {restaurant.city}.",
        "city": restaurant.city,
        "rating": restaurant.rating,
        "price_band": restaurant.price_band,
        "is_open": restaurant.is_open,
        "open_hours": restaurant.open_hours,
    }


def dish_fields(dish: Dish, restaurant: Restaurant, user: User) -> dict:
    return {
        "dish_id": dish.id,
        "name": dish.name,
        "price": dish.price,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": dish.allergens,
        "rating": dish.rating,
        "eta_minutes": eta_minutes(user, restaurant, dish.prep_minutes),
    }


async def load_user_and_cart(db: AsyncSession, user_id: int) -> tuple[User, Cart]:
    return (await db.execute(select(User, Cart).join(Cart).where(User.id == user_id))).one()


def match_query(rows: list[Row], query: str) -> list[Row]:
    """Rows where every word of the query appears.

    Dish names and cuisines are tried first. Restaurant names come second
    because they mislead: "Biryani Express 31" sells desserts.
    """
    wanted = set(words_of(query))
    by_food = [row for row in rows if wanted <= set(words_of(f"{row[0].name} {row[1].cuisine}"))]
    return by_food or [row for row in rows if wanted <= set(words_of(f"{row[1].name} {row[1].id}"))]


def explain_no_match(rows: list[Row], query: str, city: str) -> str:
    """Say honestly that the query matches nothing open here, and what is close."""
    closed = sorted({r.name for _, r in match_query(rows, query)})
    if closed:
        return f"'{query}' is only at restaurants that are closed now: {', '.join(closed)}."
    dishes = {dish.name.split(" (")[0] for dish, r in rows if r.is_open}
    names = {r.name for _, r in rows}
    close = get_close_matches(query.title(), sorted(dishes | names), n=3, cutoff=0.6)
    hint = f" Similar names here: {', '.join(close)}." if close else ""
    return f"Nothing open in {city} matches '{query}'.{hint} Don't invent one: offer something else."


def cuisine_name(cuisine: str) -> str:
    wanted = words_of(cuisine)
    for name in CUISINES:
        if words_of(name) == wanted:
            return name
    raise Refusal("UNKNOWN_CUISINE", f"Unknown cuisine '{cuisine}'. Use one of: {', '.join(CUISINES)}.")


async def search(
    db: AsyncSession,
    user_id: int,
    *,
    query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    avoid_allergens: list[str] = (),
    diet: str | None = None,
    sort_by: SortBy = "rating",
    limit: int = 5,
) -> SearchResult:
    user, cart = await load_user_and_cart(db, user_id)
    asked_diet = strictest(diet, "veg" if veg_only else "nonveg")
    rules = FoodRules.for_user(user, cart, allergens=avoid_allergens, diet=asked_diet)
    in_city = select(Dish, Restaurant).join(Restaurant).where(Restaurant.city == user.city).order_by(Dish.id)
    everything: list[Row] = list(await db.execute(in_city))
    rows = [row for row in everything if row[1].is_open]

    def nothing(message: str) -> SearchResult:
        return SearchResult(restaurants=[], matching_dishes=0, message=message, warnings=rules.warnings)

    if query and words_of(query):
        rows = match_query(rows, query)
        if not rows:
            return nothing(explain_no_match(everything, query, user.city))

    # One filter at a time, so if nothing is left we know which one did it.
    # The safety rules go last: then we can say "it exists, but not for you".
    filters: list[tuple[str, Callable[[Dish, Restaurant], bool]]] = []
    if cuisine:
        name = cuisine_name(cuisine)
        filters.append((f"cuisine {name}", lambda d, r: r.cuisine == name))
    if max_price is not None:
        filters.append((f"price up to ₹{max_price}", lambda d, r: d.price <= max_price))
    if min_rating is not None:
        filters.append((f"restaurant rating {min_rating} or more", lambda d, r: r.rating >= min_rating))
    if min_spice is not None:
        filters.append((f"spice level {min_spice} or more", lambda d, r: d.spice_level >= min_spice))
    if max_spice is not None:
        filters.append((f"spice level {max_spice} or less", lambda d, r: d.spice_level <= max_spice))
    if max_eta_minutes is not None:
        label = f"delivery within {max_eta_minutes} minutes"
        filters.append((label, lambda d, r: eta_minutes(user, r, d.prep_minutes) <= max_eta_minutes))
    filters.append((f"your {rules.diet} diet", lambda d, r: diet_problem(d, rules) is None))
    if rules.allergens:
        listed = ", ".join(sorted(rules.allergens)).replace("_", " ")
        filters.append((f"your allergies ({listed})", lambda d, r: allergen_problem(d, rules) is None))

    for label, keep in filters:
        left = [row for row in rows if keep(*row)]
        if not left:
            message = f"{len(rows)} dishes in {user.city} matched until this was applied: {label}. None are left."
            if cuisine and label.startswith("cuisine"):
                served = ", ".join(sorted({r.cuisine for _, r in rows}))
                message = f"No open restaurant in {user.city} fits {label}. Available for this search: {served}."
            return nothing(message + " Tell the user and offer something else.")
        rows = left

    sort_keys = {
        "rating": lambda row: (-row[0].rating, row[0].price),
        "price": lambda row: (row[0].price, -row[0].rating),
        "eta": lambda row: (eta_minutes(user, row[1], row[0].prep_minutes), row[0].price),
    }
    hits: dict[str, RestaurantHit] = {}
    for dish, restaurant in sorted(rows, key=sort_keys[sort_by]):
        if restaurant.id not in hits:
            if len(hits) == limit:
                continue
            hits[restaurant.id] = RestaurantHit(**restaurant_fields(restaurant), dishes=[])
        if len(hits[restaurant.id].dishes) < DISHES_PER_RESTAURANT:
            hits[restaurant.id].dishes.append(DishOut(**dish_fields(dish, restaurant, user)))

    return SearchResult(
        restaurants=list(hits.values()),
        matching_dishes=len(rows),
        message=f"{len(rows)} dishes match and are safe for this user.",
        warnings=rules.warnings,
    )


async def get_menu(db: AsyncSession, user_id: int, restaurant_id: str) -> MenuResult:
    """The full menu, from any city. Dishes the user can't have stay visible, with the reason."""
    restaurant = await db.get(Restaurant, restaurant_id.strip().upper())
    if restaurant is None:
        raise Refusal("RESTAURANT_NOT_FOUND", f"There is no restaurant '{restaurant_id}'. Use search to find its id.")
    user, cart = await load_user_and_cart(db, user_id)
    rules = FoodRules.for_user(user, cart)
    menu = []
    for dish in await db.scalars(select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id)):
        problems = problems_with(dish, restaurant, rules)
        reason = " ".join(problems) or None
        menu.append(MenuDish(**dish_fields(dish, restaurant, user), allowed=not problems, blocked_reason=reason))
    menu.sort(key=lambda dish: not dish.allowed)  # allowed dishes first
    return MenuResult(restaurant=RestaurantOut(**restaurant_fields(restaurant)), dishes=menu, warnings=rules.warnings)
