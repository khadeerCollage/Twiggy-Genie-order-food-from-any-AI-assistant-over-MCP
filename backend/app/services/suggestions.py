"""What to suggest before the user has said anything: their usual, and what suits the time of day."""

from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Dish, Order, OrderItem, Restaurant
from app.schemas import Suggestion, Suggestions
from app.services.catalogue import dish_fields, load_user_and_cart
from app.services.guardrails import FoodRules, problems_with

INDIA = timezone(timedelta(hours=5, minutes=30))
ORDERS_REMEMBERED = 20
SHOWN = 3

# (from this hour, name of the meal, cuisines that suit it)
MEALS = (
    (0, "late night", ("Desserts", "Street Food")),
    (5, "breakfast", ("South Indian", "Healthy")),
    (11, "lunch", ("North Indian", "Biryani", "South Indian")),
    (16, "evening snacks", ("Street Food", "Desserts")),
    (19, "dinner", ("Biryani", "North Indian", "Chinese")),
    (23, "late night", ("Desserts", "Street Food")),
)


def meal_at(now: datetime) -> tuple[str, tuple[str, ...]]:
    hour = now.astimezone(INDIA).hour
    _, name, cuisines = [meal for meal in MEALS if meal[0] <= hour][-1]
    return name, cuisines


async def find_usual(db: AsyncSession, user_id: int) -> list[Suggestion]:
    """The dishes ordered most often, if they can still be ordered today.

    The same guardrails run again: since the last order the restaurant may have
    closed, or the user may have moved or added an allergy.
    """
    user, cart = await load_user_and_cart(db, user_id)
    rules = FoodRules.for_user(user, cart)
    recent = (
        select(Order.id)
        .where(Order.user_id == user_id, Order.cancelled_at.is_(None))
        .order_by(Order.id.desc())
        .limit(ORDERS_REMEMBERED)
    )
    query = (
        select(OrderItem.order_id, Dish, Restaurant)
        .join(Dish, OrderItem.dish_id == Dish.id)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(OrderItem.order_id.in_(recent))
        .order_by(OrderItem.order_id.desc(), Dish.id)
    )
    rows = [(dish, place) for _, dish, place in await db.execute(query)]
    # Counted by order, not by quantity: 10 dosas for one party is not a habit.
    # Equal counts keep the newest first, because the rows are newest first.
    times = Counter(dish.id for dish, _ in rows)
    known = {dish.id: (dish, place) for dish, place in rows}
    return [
        Suggestion(**dish_fields(*known[id], user), restaurant_name=known[id][1].name, times_ordered=count)
        for id, count in times.most_common()
        if not problems_with(*known[id], rules)
    ][:SHOWN]


async def suggest(db: AsyncSession, user_id: int, now: datetime | None = None) -> Suggestions:
    user, cart = await load_user_and_cart(db, user_id)
    rules = FoodRules.for_user(user, cart)
    meal, cuisines = meal_at(now or datetime.now(timezone.utc))
    query = (
        select(Dish, Restaurant)
        .join(Restaurant)
        .where(Restaurant.city == user.city, Restaurant.is_open, Restaurant.cuisine.in_(cuisines))
        .order_by(Dish.rating.desc(), Dish.price, Dish.id)
    )
    usual = await find_usual(db, user_id)
    seen = {dish.dish_id for dish in usual}
    picks: dict[str, Suggestion] = {}
    for dish, place in await db.execute(query):
        name = dish.name.split(" (")[0]  # not three sizes of the same dish
        if name not in picks and dish.id not in seen and not problems_with(dish, place, rules):
            picks[name] = Suggestion(**dish_fields(dish, place, user), restaurant_name=place.name, times_ordered=0)
        if len(picks) == SHOWN:
            break
    return Suggestions(meal=meal, usual=usual, popular=list(picks.values()))
