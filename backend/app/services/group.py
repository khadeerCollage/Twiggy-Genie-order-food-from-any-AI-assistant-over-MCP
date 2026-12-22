"""Group orders: friends with a link add their own dishes to one person's cart.

A friend needs no account and can only do one thing: set the quantity of a dish
for themselves. Only the owner of the cart can review, pay for and place it.
Every change raises the cart's version, so a preview that the owner already saw
stops working, and they see the new total before saying yes.
"""

import secrets

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CartItem, Dish, GroupLink, Restaurant, User
from app.schemas import Friend, GroupMenu, MenuDish, RestaurantOut
from app.services.cart import cart_lines, lock_cart
from app.services.catalogue import dish_fields, restaurant_fields
from app.services.errors import Refusal
from app.services.guardrails import FoodRules, problems_with

MOST_FRIENDS = 10


async def find_code(db: AsyncSession, host_id: int) -> str | None:
    return await db.scalar(select(GroupLink.code).where(GroupLink.host_id == host_id))


async def open_group(db: AsyncSession, host_id: int) -> str:
    """Make the link, or return the one that is already open."""
    await lock_cart(db, host_id)  # two clicks at once must not make two links
    code = await find_code(db, host_id)
    if code is None:
        if not await cart_lines(db, host_id):
            raise Refusal("EMPTY_CART", "Add a dish first. Friends then choose from the same restaurant.")
        code = secrets.token_urlsafe(9)
        db.add(GroupLink(code=code, host_id=host_id))
        await db.commit()
    return code


async def close_group(db: AsyncSession, host_id: int) -> None:
    """The link stops working. What friends already added stays."""
    await db.execute(delete(GroupLink).where(GroupLink.host_id == host_id))
    await db.commit()


async def find_host(db: AsyncSession, code: str) -> int:
    host_id = await db.scalar(select(GroupLink.host_id).where(GroupLink.code == code))
    if host_id is None:
        raise Refusal("GROUP_NOT_FOUND", "This group order has ended, or the link is wrong. Ask your friend for a new one.")
    return host_id


def rules_of(friend: Friend, host: User) -> FoodRules:
    return FoodRules(diet=friend.diet, allergens=frozenset(friend.allergens), city=host.city)


async def group_menu(db: AsyncSession, code: str, friend: Friend) -> GroupMenu:
    host_id = await find_host(db, code)
    host = await db.get(User, host_id)
    lines = await cart_lines(db, host_id)
    if not lines:
        raise Refusal("GROUP_NOT_FOUND", "Your friend's cart is empty right now. Ask them to choose a restaurant first.")
    restaurant = lines[0][2]
    rules = rules_of(friend, host)
    menu = []
    for dish in await db.scalars(select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.name, Dish.id)):
        problems = problems_with(dish, restaurant, rules)
        reason = " ".join(problems) or None
        menu.append(MenuDish(**dish_fields(dish, restaurant, host), allowed=not problems, blocked_reason=reason))
    menu.sort(key=lambda dish: not dish.allowed)
    return GroupMenu(
        host_name=host.name.split()[0],
        restaurant=RestaurantOut(**restaurant_fields(restaurant)),
        dishes=menu,
        mine={dish.id: item.quantity for item, dish, _ in lines if item.person_id == friend.person_id},
        warnings=rules.warnings,
    )


async def set_friend_item(db: AsyncSession, code: str, friend: Friend, dish_id: str, quantity: int) -> None:
    host_id = await find_host(db, code)
    host, cart = await lock_cart(db, host_id)
    await find_host(db, code)  # again: the order may have been placed while we waited for the lock
    lines = await cart_lines(db, host_id)
    dish_id = dish_id.strip().upper()
    mine = next((item for item, dish, _ in lines if item.person_id == friend.person_id and dish.id == dish_id), None)

    if quantity == 0:
        if mine:
            await db.delete(mine)
    else:
        dish = await db.get(Dish, dish_id)
        if not lines or dish is None or dish.restaurant_id != lines[0][2].id:
            raise Refusal("DISH_NOT_FOUND", "This dish is not on the menu of this group order. Reload the page.")
        restaurant = await db.get(Restaurant, dish.restaurant_id)
        problems = problems_with(dish, restaurant, rules_of(friend, host))
        if problems:
            raise Refusal("NOT_ALLOWED", " ".join(problems))
        friends = {item.person_id for item, _, _ in lines if item.person_id}
        if friend.person_id not in friends and len(friends) >= MOST_FRIENDS:
            raise Refusal("GROUP_FULL", f"This group order is full: {MOST_FRIENDS} friends have joined.")
        if mine is None:
            mine = CartItem(user_id=host_id, dish_id=dish_id, person_id=friend.person_id)
            db.add(mine)
        mine.quantity = quantity
        # Kept with the dish, so the same rules are checked again when ordering.
        mine.person_name, mine.person_diet, mine.person_allergens = friend.name, friend.diet, friend.allergens
    cart.version += 1
    await db.commit()


async def remove_friend_item(db: AsyncSession, host_id: int, person_id: str, dish_id: str) -> None:
    """The host takes a friend's dish off the cart."""
    _, cart = await lock_cart(db, host_id)
    theirs = (CartItem.user_id == host_id, CartItem.person_id == person_id, CartItem.dish_id == dish_id)
    await db.execute(delete(CartItem).where(*theirs, CartItem.person_id != ""))
    cart.version += 1
    await db.commit()
