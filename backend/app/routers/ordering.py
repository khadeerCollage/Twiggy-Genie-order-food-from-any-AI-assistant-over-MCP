"""Cart and order routes for the website. All the rules are in the services."""

from fastapi import APIRouter

from app.deps import CurrentUser, Db
from app.schemas import AddItem, CartOut, OrderOut, PlaceIn, PlaceOut, PreviewIn, PreviewOut
from app.services import cart, orders

router = APIRouter(prefix="/api")


@router.get("/cart")
async def read_cart(user: CurrentUser, db: Db) -> CartOut:
    return await cart.view_cart(db, user.id)


@router.post("/cart/items")
async def add_item(body: AddItem, user: CurrentUser, db: Db) -> CartOut:
    return await cart.add_to_cart(db, user.id, **body.model_dump())


@router.delete("/cart/rules")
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


@router.post("/orders/{order_id}/cancel")
async def cancel(order_id: int, user: CurrentUser, db: Db) -> OrderOut:
    return await orders.cancel_order(db, user.id, order_id)
