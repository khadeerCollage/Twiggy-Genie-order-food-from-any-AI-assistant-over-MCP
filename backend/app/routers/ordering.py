"""Cart and order routes for the website. All the rules are in the services."""

import asyncio

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.deps import CurrentUser, Db, PeopleOnly
from app.schemas import AddItem, CartOut, OrderOut, PlaceIn, PlaceOut, PreviewIn, PreviewOut
from app.db import new_session
from app.services import cart, orders

router = APIRouter(prefix="/api")


@router.get("/cart")
async def read_cart(user: CurrentUser, db: Db) -> CartOut:
    return await cart.view_cart(db, user.id, show_names=True)


@router.post("/cart/items")
async def add_item(body: AddItem, user: CurrentUser, db: Db) -> CartOut:
    return await cart.add_to_cart(db, user.id, **body.model_dump())


@router.delete("/cart/rules", dependencies=[PeopleOnly])
async def forget_chat_rules(user: CurrentUser, db: Db) -> CartOut:
    """The user removes allergies and diet limits they mentioned in chat."""
    return await cart.clear_chat_rules(db, user.id)


@router.post("/orders/preview")
async def preview(body: PreviewIn, user: CurrentUser, db: Db) -> PreviewOut:
    return await cart.preview_order(db, user.id, body.max_total)


@router.post("/orders")
async def place(body: PlaceIn, user: CurrentUser, db: Db) -> PlaceOut:
    return await orders.place_order(db, user.id, body.confirmation_id)


@router.get("/orders")
async def read_orders(user: CurrentUser, db: Db) -> list[OrderOut]:
    return await orders.list_orders(db, user.id)


@router.get("/orders/{order_id}")
async def read_order(order_id: int, user: CurrentUser, db: Db) -> OrderOut:
    return await orders.track_order(db, user.id, order_id)


CHECK_EVERY = 5  # seconds. An order lasts 5 minutes, so this stays cheap


@router.get("/orders/{order_id}/events")
async def follow_order(order_id: int, user: CurrentUser, db: Db) -> StreamingResponse:
    """Push every status change to the browser until the order is finished."""
    user_id = user.id
    await orders.track_order(db, user_id, order_id)  # answers 404 now, not halfway through a stream

    async def events():
        last = None
        while True:
            # A new short session each time: a stream must not hold a database connection.
            async with new_session() as session:
                order = await orders.track_order(session, user_id, order_id)
            if order.status != last:
                last = order.status
                yield f"data: {order.model_dump_json()}\n\n"
            else:
                yield "event: still_here\ndata: {}\n\n"  # so the browser can tell a quiet order from a dead line
            if order.status in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(CHECK_EVERY)

    return StreamingResponse(events(), media_type="text/event-stream")


@router.post("/orders/{order_id}/cancel")
async def cancel(order_id: int, user: CurrentUser, db: Db) -> OrderOut:
    return await orders.cancel_order(db, user.id, order_id)
