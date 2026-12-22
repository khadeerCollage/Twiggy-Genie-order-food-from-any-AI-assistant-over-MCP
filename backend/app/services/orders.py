"""Place, track and cancel orders."""

from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CartItem, Confirmation, GroupLink, Order, OrderItem, Restaurant
from app.schemas import OrderItemOut, OrderOut, PlaceOut
from app.services.cart import (
    cart_eta,
    cart_lines,
    check_orderable,
    lock_cart,
    new_confirmation,
    second_yes_reasons,
    total_of,
)
from app.services.errors import Refusal
from app.services.simulator import CANCEL_WINDOW, can_cancel, status_at


async def place_order(db: AsyncSession, user_id: int, confirmation_id: str) -> PlaceOut:
    """Turn a confirmed preview into an order.

    The order of these checks matters:
    1. Lock the cart, so a double click waits here.
    2. Is it this user's id?  Someone else's looks exactly like a made-up one.
    3. Already used?          Before "cart changed", or a double click gets a confusing answer.
    4. Expired?
    5. Cart or profile changed since the preview?
    6. Food rules again, because a restaurant may have closed in between.
    7. Big or over budget?    Then this yes only earns a second question.
    """
    now = datetime.now(timezone.utc)
    user, cart = await lock_cart(db, user_id)

    confirmation = await db.scalar(
        select(Confirmation).where(Confirmation.id == confirmation_id.strip(), Confirmation.user_id == user_id)
    )
    if confirmation is None:
        raise Refusal("INVALID_CONFIRMATION", "That confirmation id is not valid. Call preview_order to get one.")
    if confirmation.used_at:
        order = await db.scalar(select(Order).where(Order.confirmation_id == confirmation.id))
        if order:
            raise Refusal("ALREADY_PLACED", f"This was already placed as order {order.id}. Nothing new was ordered.")
        raise Refusal("USE_NEWER_ID", "This id was replaced. Use the newer confirmation_id, after the user's second yes.")
    if confirmation.expires_at <= now:
        raise Refusal("CONFIRMATION_EXPIRED", "That preview has expired. Call preview_order and ask the user again.")
    if confirmation.cart_version != cart.version:
        raise Refusal("CART_CHANGED", "The cart or profile changed after that preview. Preview again and ask the user.")

    lines = await cart_lines(db, user_id)
    check_orderable(user, cart, lines)
    total = total_of(lines)
    if total != confirmation.total:
        raise Refusal("CART_CHANGED", "A price changed after that preview. Preview again and ask the user.")

    confirmation.used_at = now
    reasons = second_yes_reasons(user, total)
    if reasons and confirmation.level == 1:
        second = new_confirmation(user_id, cart, total, level=2)
        db.add(second)
        await db.commit()
        return PlaceOut(
            order_placed=False,
            status="needs_second_confirmation",
            order=None,
            confirmation_id=second.id,
            reasons=reasons,
            message="NOT ordered yet. Tell the user why and ask again. "
            "Only if they say yes again, call place_order with this new confirmation_id.",
        )

    restaurant = lines[0][2]
    order = Order(
        user_id=user_id,
        restaurant_id=restaurant.id,
        confirmation_id=confirmation.id,
        total=total,
        address=user.address,
        eta_minutes=cart_eta(user, lines),
        placed_at=now,
    )
    db.add(order)
    await db.flush()  # gives the order an id
    # In a group order several people may have chosen the same dish.
    quantities = Counter()
    for item, dish, _ in lines:
        quantities[dish] += item.quantity
    items = [
        OrderItem(order_id=order.id, dish_id=dish.id, name=dish.name, price=dish.price, quantity=quantity)
        for dish, quantity in quantities.items()
    ]
    db.add_all(items)
    await db.execute(delete(CartItem).where(CartItem.user_id == user_id))
    await db.execute(delete(GroupLink).where(GroupLink.host_id == user_id))  # friends can't add any more
    cart.version += 1
    # Allergies and diets said in chat stay. Only the user can lift them, on the slip.
    await db.commit()
    return PlaceOut(
        order_placed=True,
        status="placed",
        order=describe_order(order, restaurant.name, items),
        confirmation_id=None,
        reasons=[],
        message=f"Order {order.id} is placed.",
    )


def describe_order(order: Order, restaurant_name: str, items: list[OrderItem]) -> OrderOut:
    now = datetime.now(timezone.utc)
    return OrderOut(
        order_id=order.id,
        status=status_at(order.placed_at, order.cancelled_at, now),
        restaurant_name=restaurant_name,
        items=[OrderItemOut(dish_id=i.dish_id, name=i.name, price=i.price, quantity=i.quantity) for i in items],
        total=order.total,
        deliver_to=order.address,
        placed_at=order.placed_at,
        eta_minutes=order.eta_minutes,
        can_cancel=can_cancel(order.placed_at, order.cancelled_at, now),
        cancellable_until=order.placed_at + CANCEL_WINDOW,
    )


LARGEST_ID = 2**31 - 1  # the biggest number the id column holds


async def find_order(db: AsyncSession, user_id: int, order_id: int | None, lock: bool = False) -> Order:
    """The user's order, or their latest. Another user's order is simply "not found"."""
    query = select(Order).where(Order.user_id == user_id).order_by(Order.id.desc()).limit(1)
    if order_id is not None:
        query = query.where(Order.id == max(0, min(order_id, LARGEST_ID)))
    order = await db.scalar(query.with_for_update() if lock else query)
    if order is None:
        raise Refusal("ORDER_NOT_FOUND", "You have no orders yet." if order_id is None else f"You have no order {order_id}.")
    return order


async def with_details(db: AsyncSession, order: Order) -> OrderOut:
    restaurant = await db.get(Restaurant, order.restaurant_id)
    items = await db.scalars(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.dish_id))
    return describe_order(order, restaurant.name, list(items))


async def track_order(db: AsyncSession, user_id: int, order_id: int | None = None) -> OrderOut:
    return await with_details(db, await find_order(db, user_id, order_id))


async def cancel_order(db: AsyncSession, user_id: int, order_id: int | None = None) -> OrderOut:
    order = await find_order(db, user_id, order_id, lock=True)
    now = datetime.now(timezone.utc)
    if order.cancelled_at:
        raise Refusal("ALREADY_CANCELLED", f"Order {order.id} is already cancelled.")
    if not can_cancel(order.placed_at, None, now):
        status = status_at(order.placed_at, None, now)
        raise Refusal("TOO_LATE", f"Order {order.id} is {status}, so it can't be cancelled any more.")
    order.cancelled_at = now
    await db.commit()
    return await with_details(db, order)


async def list_orders(db: AsyncSession, user_id: int, limit: int = 20) -> list[OrderOut]:
    """Newest first. Two queries in total, however many orders there are."""
    query = (
        select(Order, Restaurant.name)
        .join(Restaurant)
        .where(Order.user_id == user_id)
        .order_by(Order.id.desc())
        .limit(limit)
    )
    orders = list(await db.execute(query))
    items: dict[int, list[OrderItem]] = {order.id: [] for order, _ in orders}
    for item in await db.scalars(select(OrderItem).where(OrderItem.order_id.in_(items)).order_by(OrderItem.dish_id)):
        items[item.order_id].append(item)
    return [describe_order(order, name, items[order.id]) for order, name in orders]
