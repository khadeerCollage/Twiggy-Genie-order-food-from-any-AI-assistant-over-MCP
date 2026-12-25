"""Search restaurants and dishes, and show a menu."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Cart, Dish, Restaurant, User
from app.schemas import DishOut, MenuDish, MenuResult, RestaurantHit, RestaurantOut, SearchResult
from app.services.errors import Refusal
from app.services.money import rupees
from app.services.eta import eta_minutes
from app.services.guardrails import FoodRules, allergen_problem, diet_problem, problems_with, strictest
from app.services.normalise import normalise_allergens, words_of
from app.services.price_words import take_price_limit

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


def match_food(rows: list[Row], query: str) -> list[Row]:
    """Rows where every word is in the dish name or the cuisine."""
    wanted = set(words_of(query))
    return [row for row in rows if wanted and wanted <= set(words_of(f"{row[0].name} {row[1].cuisine}"))]


def match_restaurant(rows: list[Row], query: str) -> list[Row]:
    """Rows of a restaurant named in the query, or given by its id.

    One word is never enough, because names mislead: "Biryani Express 31" sells
    desserts, so it is not an answer to "biryani".
    """
    wanted = set(words_of(query))
    if len(wanted) < 2:
        return [row for row in rows if wanted == {row[1].id.lower()}]
    return [row for row in rows if wanted <= set(words_of(row[1].name))]


# AI models often send wishes as search words: "spicy vegetarian dinner under 300".
# No dish is called that, so we turn these words into filters and drop the empty ones.
WISHES = {
    "spicy": {"min_spice": 3},
    "hot": {"min_spice": 3},
    "mild": {"max_spice": 2},
    "light": {"max_spice": 2},
    "cheap": {"sort_by": "price"},
    "cheapest": {"sort_by": "price"},
    "quick": {"sort_by": "eta"},
    "fast": {"sort_by": "eta"},
    "fastest": {"sort_by": "eta"},
    "veg": {"diet": "veg"},
    "vegetarian": {"diet": "veg"},
    "jain": {"diet": "jain"},
}
SAME_AS = {"sweet": "dessert", "biriyani": "biryani", "briyani": "biryani", "idly": "idli", "dosai": "dosa"}
EMPTY_WORDS = set(
    "a an and any around at best breakfast can deliver dinner dish eat extra find food for from get give good have i in "
    "item like lunch me meal menu my near nearby need nice now of one option or order people person please popular pure "
    "restaurant show snack some something special tasty the there to today tonight two very want with you".split()
)
ALLERGEN_FREE = re.compile(r"\b(?:(tree|shell)[ -])?(\w+)[ -]free\b", re.IGNORECASE)
NOT_SPICY = re.compile(r"\b(?:less|not|non|no|low)[ -](?:too |very |so )?spicy\b", re.IGNORECASE)
NON_VEG = re.compile(r"\bnon[ -]?veg(?:etarian)?\b", re.IGNORECASE)
IN_MINUTES = re.compile(r"\b(?:in |within |under |less than )*(\d+) ?min(?:ute)?s?\b", re.IGNORECASE)


@dataclass
class ReadQuery:
    words: str  # what is left to look for in names
    filters: dict  # what we understood as a filter instead
    place: str | None  # "masala dosa from Chaat Hub 1" -> "Chaat Hub 1"
    rest: str = ""  # the query without filters, to look for a restaurant name
    place_is_firm: bool = True  # "from" names a place; "at" may not: "dinner at 8"


def read_query(query: str, at_is_place: bool = True) -> ReadQuery:
    """Split "spicy paneer under 300 from Chaat Hub 1" into its parts."""
    text, filters = query, {}
    # "Gluten free" is an allergy and "non-veg" is one word, so whole phrases go first.
    text = re.sub(r"\begg ?less\b", "egg free", text, flags=re.IGNORECASE)
    allergens = [match[0] for match in ALLERGEN_FREE.finditer(text)]
    if allergens:
        filters["avoid_allergens"] = normalise_allergens(allergens)
        text = ALLERGEN_FREE.sub(" ", text)
    if NOT_SPICY.search(text):
        filters["max_spice"] = 2
        text = NOT_SPICY.sub(" ", text)
    if NON_VEG.search(text):
        filters["only_nonveg"] = True
        text = NON_VEG.sub(" ", text)
    if minutes := IN_MINUTES.search(text):
        filters["max_eta_minutes"] = int(minutes[1])
        text = IN_MINUTES.sub(" ", text)
    text, limit = take_price_limit(text)
    if limit:
        filters["max_price"] = limit
    food, _, place = text.partition(" from ")
    firm = bool(place)
    if not place and at_is_place:
        food, _, place = text.partition(" at ")
    words = [SAME_AS.get(word, word) for word in words_of(food)]
    for word in words:
        filters = {**WISHES.get(word, {}), **filters}  # the phrases above win
    left = [word for word in words if word not in WISHES and word not in EMPTY_WORDS and not word.isdigit()]
    # "veg Desi Cafe 55 under 300": the restaurant is "Desi Cafe 55".
    rest = " ".join(word for word in words_of(text) if word not in WISHES)
    return ReadQuery(" ".join(left), filters, place.strip() or None, rest, firm)


def restaurant_words(query: str) -> str:
    """ "the Chaat Hub 1 menu" -> "chaat hub 1" """
    return " ".join(word for word in words_of(query) if word not in EMPTY_WORDS)


def explain_no_match(rows: list[Row], query: str, asked_for: str, city: str) -> str:
    """Say honestly that nothing here has this name, and what comes close."""
    if not asked_for.isascii():
        return f"Menus are written in English. Write '{asked_for}' in English letters and search again."
    closed_rows = [row for row in rows if not row[1].is_open]
    named = match_restaurant(closed_rows, restaurant_words(asked_for))
    closed = sorted({r.name for _, r in named or match_food(closed_rows, query)})
    if closed:
        return f"'{asked_for}' is only at restaurants that are closed now: {', '.join(closed)}."

    message = f"There is no dish or restaurant called '{asked_for}' in {city}. It isn't closed: it doesn't exist here."
    open_rows = [row for row in rows if row[1].is_open]
    names = {dish.name.split(" (")[0] for dish, _ in open_rows} | {r.name for _, r in open_rows}
    close = get_close_matches(query.title(), sorted(names), n=3, cutoff=0.6)
    if close:
        message += f" Similar names: {', '.join(close)}."
    # "paneer biryani" finds nothing, but "paneer" alone might.
    single_words = [word for word in dict.fromkeys(words_of(query)) if word != query and not word.isdigit()]
    found = [word for word in single_words if match_food(open_rows, word)]
    if found:
        message += f" These words do find dishes when searched alone: {', '.join(found)}."
    return message + " Tell the user, and offer something that exists."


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
    in_city = select(Dish, Restaurant).join(Restaurant).where(Restaurant.city == user.city).order_by(Dish.id)
    everything: list[Row] = list(await db.execute(in_city))
    rows = [row for row in everything if row[1].is_open]

    # 1. The exact words as food: "veg hakka noodles" is a real dish name.
    # 2. The same words, read as wishes: "spicy paneer" is paneer with min_spice 3.
    # 3. The name of a restaurant.
    only_nonveg = False
    name_words = ""
    if query and words_of(query):
        read = read_query(query)
        at_place = match_restaurant(rows, restaurant_words(read.place)) if read.place else []
        if read.place and not at_place and not read.place_is_firm:
            read = read_query(query, at_is_place=False)  # "dinner at 8" names no restaurant
        name_words = read.words
        within = at_place or ([] if read.place else rows)  # a place we don't know must not be ignored
        matched = match_food(within, query) if name_words else []
        if not matched:
            matched = match_food(within, name_words) if name_words else within
            wishes = read.filters
            min_spice = wishes.get("min_spice") if min_spice is None else min_spice
            max_spice = wishes.get("max_spice") if max_spice is None else max_spice
            max_price = wishes.get("max_price") if max_price is None else max_price
            max_eta_minutes = wishes.get("max_eta_minutes") if max_eta_minutes is None else max_eta_minutes
            sort_by = wishes.get("sort_by", sort_by)
            only_nonveg = "only_nonveg" in wishes
            avoid_allergens = [*avoid_allergens, *wishes.get("avoid_allergens", [])]
            diet = strictest(diet, wishes.get("diet")) if diet or "diet" in wishes else None
        rows = matched or match_restaurant(rows, restaurant_words(query)) or match_restaurant(rows, restaurant_words(read.rest))

    asked_diet = strictest(diet, "veg" if veg_only else "nonveg")
    rules = FoodRules.for_user(user, cart, allergens=avoid_allergens, diet=asked_diet)

    def nothing(message: str) -> SearchResult:
        return SearchResult(restaurants=[], matching_dishes=0, message=message, warnings=rules.warnings)

    if not rows:
        return nothing(explain_no_match(everything, name_words, query or "", user.city))

    # One filter at a time, so if nothing is left we know which one did it.
    # The safety rules go last: then we can say "it exists, but not for you".
    filters: list[tuple[str, Callable[[Dish, Restaurant], bool]]] = []
    if cuisine:
        name = cuisine_name(cuisine)
        filters.append((f"cuisine {name}", lambda d, r: r.cuisine == name))
    if max_price is not None:
        filters.append((f"price up to {rupees(max_price)}", lambda d, r: d.price <= max_price))
    if min_rating is not None:
        filters.append((f"restaurant rating {min_rating} or more", lambda d, r: r.rating >= min_rating))
    if only_nonveg:
        filters.append(("non-vegetarian", lambda d, r: d.veg_type == "nonveg"))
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

    applied = "; ".join(label for label, _ in filters)
    return SearchResult(
        restaurants=list(hits.values()),
        matching_dishes=len(rows),
        message=f"{len(rows)} dishes match and are safe for this user. Applied: {applied}.",
        warnings=rules.warnings,
    )


async def get_menu(db: AsyncSession, user_id: int, restaurant_id: str) -> MenuResult:
    """The full menu, from any city. Dishes the user can't have stay visible, with the reason."""
    restaurant = await db.get(Restaurant, restaurant_id.strip().upper())
    if restaurant is None:
        # AI models often send the name. Names are unique in the dataset.
        by_name = func.lower(Restaurant.name) == restaurant_id.strip().lower()
        restaurant = await db.scalar(select(Restaurant).where(by_name))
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
