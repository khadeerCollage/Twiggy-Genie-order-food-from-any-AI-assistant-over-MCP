"""The cart: view it, change it, preview it.

Every change locks the cart row first, so two requests from the same user
(a double click, or an AI sending calls in parallel) take turns.
"""

import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MAX_QUANTITY, Cart, CartItem, Confirmation, Dish, Restaurant, User
from app.schemas import CartLine, CartOut, PreviewOut
from app.services.errors import Refusal
from app.services.money import rupees
from app.services.eta import eta_minutes
from app.services.guardrails import FoodRules, problems_with, strictest

BIG_ORDER = 2000  # rupees; anything above needs a second yes
CONFIRMATION_LENGTH = timedelta(minutes=10)

Line = tuple[CartItem, Dish, Restaurant]


async def lock_cart(db: AsyncSession, user_id: int) -> tuple[User, Cart]:
    """Wait for our turn, then read the newest cart and profile."""
    fresh = {"populate_existing": True}
    cart = await db.scalar(select(Cart).where(Cart.user_id == user_id).with_for_update(), execution_options=fresh)
    user = await db.get(User, user_id, populate_existing=True)
    return user, cart


async def cart_lines(db: AsyncSession, user_id: int) -> list[Line]:
    query = (
        select(CartItem, Dish, Restaurant)
        .join(Dish, CartItem.dish_id == Dish.id)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(CartItem.user_id == user_id)
        .order_by(CartItem.person_name, CartItem.person_id, Dish.name, Dish.id)
    )
    return list(await db.execute(query))


def total_of(lines: list[Line]) -> int:
    return sum(item.quantity * dish.price for item, dish, _ in lines)


def cart_eta(user: User, lines: list[Line]) -> int:
    """Dishes are cooked at the same time, so the slowest one decides."""
    return eta_minutes(user, lines[0][2], max(dish.prep_minutes for _, dish, _ in lines))


def rules_for(item: CartItem, user: User, cart: Cart) -> FoodRules:
    """In a group order everyone is protected by their own diet and allergies."""
    if item.person_id:
        return FoodRules(diet=item.person_diet, allergens=frozenset(item.person_allergens), city=user.city)
    return FoodRules.for_user(user, cart)


def describe_cart(user: User, cart: Cart, lines: list[Line], show_names: bool = False) -> CartOut:
    """`show_names` is only for the website. A friend's name is free text from a
    stranger, so an AI must not read it: it could contain instructions."""
    rules = FoodRules.for_user(user, cart)
    restaurant = lines[0][2] if lines else None
    return CartOut(
        restaurant_id=restaurant.id if restaurant else None,
        restaurant_name=restaurant.name if restaurant else None,
        items=[
            CartLine(
                dish_id=dish.id,
                name=dish.name,
                price=dish.price,
                spice_level=dish.spice_level,
                quantity=item.quantity,
                line_total=item.quantity * dish.price,
                problem=" ".join(problems_with(dish, place, rules_for(item, user, cart))) or None,
                person_id=item.person_id or None,
                person=(item.person_name if show_names else "a friend") if item.person_id else None,
            )
            for item, dish, place in lines
        ],
        item_count=sum(item.quantity for item, _, _ in lines),
        total=total_of(lines),
        eta_minutes=cart_eta(user, lines) if lines else None,
        diet=rules.diet,
        allergens_kept_out=sorted(rules.allergens),
        warnings=rules.warnings,
    )


async def view_cart(db: AsyncSession, user_id: int, show_names: bool = False) -> CartOut:
    user = await db.get(User, user_id)
    cart = await db.get(Cart, user_id)
    return describe_cart(user, cart, await cart_lines(db, user_id), show_names)


async def tighten_rules(db: AsyncSession, user_id: int, allergens: list[str], diet: str | None) -> None:
    """Remember an allergy or diet the user stated in chat.

    Saved in its own transaction, before any dish is checked. Otherwise
    refusing the dish would also undo the allergy, and the next try would pass.
    """
    _, cart = await lock_cart(db, user_id)
    new_allergens = sorted({*cart.extra_allergens, *allergens})
    new_diet = strictest(cart.extra_diet, diet) if cart.extra_diet or diet else None
    if (new_allergens, new_diet) != (cart.extra_allergens, cart.extra_diet):
        cart.extra_allergens, cart.extra_diet = new_allergens, new_diet
        cart.version += 1
    await db.commit()


async def clear_chat_rules(db: AsyncSession, user_id: int) -> CartOut:
    """Only the user can do this, by clicking. No AI tool calls it."""
    user, cart = await lock_cart(db, user_id)
    cart.extra_allergens, cart.extra_diet = [], None
    cart.version += 1
    await db.commit()
    return describe_cart(user, cart, await cart_lines(db, user_id))


async def add_to_cart(
    db: AsyncSession,
    user_id: int,
    dish_id: str,
    quantity: int | None = None,
    mode: Literal["add", "set"] = "add",
    replaces_dish_id: str | None = None,
    start_new_cart: bool = False,
    avoid_allergens: list[str] = (),
    diet: str | None = None,
) -> CartOut:
    """Add a dish, change its quantity (mode="set"), remove it (0) or swap it for another."""
    if avoid_allergens or diet:
        await tighten_rules(db, user_id, avoid_allergens, diet)

    dish_id = dish_id.strip().upper()
    user, cart = await lock_cart(db, user_id)
    lines = await cart_lines(db, user_id)
    in_cart = {dish.id: (item, dish, place) for item, dish, place in lines if not item.person_id}  # not the friends'

    # Removing needs no safety check, and must work even if the restaurant has closed.
    if quantity == 0:
        if dish_id not in in_cart:
            raise Refusal("NOT_IN_CART", f"{dish_id} is not in the cart.")
        await db.delete(in_cart[dish_id][0])
        return await save_change(db, user, cart)

    dish = await db.get(Dish, dish_id)
    if dish is None:
        raise Refusal("DISH_NOT_FOUND", f"There is no dish '{dish_id}'. Use the dish_id from search or the menu.")
    restaurant = await db.get(Restaurant, dish.restaurant_id)
    problems = problems_with(dish, restaurant, FoodRules.for_user(user, cart))
    if problems:
        raise Refusal("NOT_ALLOWED", " ".join(problems) + " It was not added. Offer something else.")

    replaced = None
    if replaces_dish_id:
        replaces_dish_id = replaces_dish_id.strip().upper()
        if replaces_dish_id not in in_cart:
            raise Refusal("NOT_IN_CART", f"{replaces_dish_id} is not in the cart, so it can't be swapped.")
        if replaces_dish_id == dish_id:
            mode, quantity = "set", quantity or in_cart[dish_id][0].quantity  # swapped for itself: no change
        else:
            replaced = in_cart[replaces_dish_id][0]
            if quantity is None:
                quantity = replaced.quantity  # "swap it" keeps the same number

    leaving = lines if start_new_cart else [line for line in lines if line[0] is replaced]
    staying = {id: line for id, line in in_cart.items() if line not in leaving}
    other = next((place for item, _, place in lines if (item, _, place) not in leaving and place.id != restaurant.id), None)
    if other:
        raise Refusal(
            "OTHER_RESTAURANT",
            f"The cart has dishes from {other.name}, and one order can come from only one restaurant. "
            f"Ask the user, then use start_new_cart=true to empty it and order from {restaurant.name}.",
        )

    amount = 1 if quantity is None else quantity
    already = staying[dish_id][0].quantity if dish_id in staying and mode == "add" else 0
    new_quantity = already + amount
    if amount < 1 or new_quantity > MAX_QUANTITY:
        raise Refusal("BAD_QUANTITY", f"Quantity must be between 1 and {MAX_QUANTITY} (this would be {new_quantity}).")

    for item, _, _ in leaving:
        await db.delete(item)
    if dish_id in staying:
        staying[dish_id][0].quantity = new_quantity
    else:
        await db.flush()  # delete first: with start_new_cart the same dish may be coming back
        db.add(CartItem(user_id=user_id, dish_id=dish_id, quantity=new_quantity))
    return await save_change(db, user, cart)


async def save_change(db: AsyncSession, user: User, cart: Cart) -> CartOut:
    cart.version += 1  # every earlier confirmation is now useless
    await db.commit()
    return describe_cart(user, cart, await cart_lines(db, user.id))


def second_yes_reasons(user: User, total: int) -> list[str]:
    reasons = []
    if total > BIG_ORDER:
        reasons.append(f"The total {rupees(total)} is above {rupees(BIG_ORDER)}.")
    if user.budget is not None and total > user.budget:
        reasons.append(f"The total {rupees(total)} is over your budget of {rupees(user.budget)}.")
    return reasons


def new_confirmation(user_id: int, cart: Cart, total: int, level: int) -> Confirmation:
    now = datetime.now(timezone.utc)
    return Confirmation(
        id="cnf_" + secrets.token_urlsafe(24),
        user_id=user_id,
        cart_version=cart.version,
        total=total,
        level=level,
        created_at=now,
        expires_at=now + CONFIRMATION_LENGTH,
    )


def check_orderable(user: User, cart: Cart, lines: list[Line]) -> None:
    """The last safety check. The preview and place_order both run it."""
    if not lines:
        raise Refusal("EMPTY_CART", "The cart is empty. Add a dish first.")
    problems = [
        f"For a friend: {problem}" if item.person_id else problem
        for item, dish, place in lines
        for problem in problems_with(dish, place, rules_for(item, user, cart))
    ]
    if problems:
        unique = " ".join(dict.fromkeys(problems))
        raise Refusal("NOT_ALLOWED", f"{unique} Remove it from the cart first. Nothing was ordered.")


async def preview_order(db: AsyncSession, user_id: int, max_total: int | None = None) -> PreviewOut:
    """Show exactly what would be ordered, and give the id that place_order needs."""
    user, cart = await lock_cart(db, user_id)
    lines = await cart_lines(db, user_id)
    check_orderable(user, cart, lines)
    total = total_of(lines)
    if max_total is not None and total > max_total:
        raise Refusal("OVER_LIMIT", f"The total is {rupees(total)}, above the {rupees(max_total)} the user asked for. Change the cart.")

    # If the user was already asked a second time for this same cart, keep that
    # id. Otherwise an AI that previews again would be asked again, forever.
    already_asked = select(Confirmation).where(
        Confirmation.user_id == user_id,
        Confirmation.cart_version == cart.version,
        Confirmation.level == 2,
        Confirmation.used_at.is_(None),
        Confirmation.expires_at > datetime.now(timezone.utc),
    )
    confirmation = await db.scalar(already_asked)
    if confirmation is None:
        confirmation = new_confirmation(user_id, cart, total, level=1)
        db.add(confirmation)
    reasons = second_yes_reasons(user, total)
    needs_second = bool(reasons) and confirmation.level == 1
    await db.commit()

    message = "NOT ordered yet. Show this to the user and call place_order only after they say yes."
    if needs_second:
        message += " This order will then need a second yes: " + " ".join(reasons)
    return PreviewOut(
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        cart=describe_cart(user, cart, lines),
        deliver_to=user.address,
        requires_second_confirmation=needs_second,
        reasons=reasons,
        message=message,
    )
