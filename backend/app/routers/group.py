"""Group orders by a shared link."""

from fastapi import APIRouter, Request

from app.deps import CurrentUser, Db, PeopleOnly
from app.schemas import Friend, FriendItem, GroupCode, GroupMenu, Id
from app.services import group
from app.services.rate_limit import RateLimit, client_address

router = APIRouter(prefix="/api")

friend_limit = RateLimit(limit=120, seconds=60)  # the link needs no login


# ---- For the owner of the cart ----


@router.get("/group")
async def read_group(user: CurrentUser, db: Db) -> GroupCode:
    return GroupCode(code=await group.find_code(db, user.id))


@router.post("/group", dependencies=[PeopleOnly])
async def start_group(user: CurrentUser, db: Db) -> GroupCode:
    return GroupCode(code=await group.open_group(db, user.id))


@router.delete("/group", status_code=204)
async def end_group(user: CurrentUser, db: Db) -> None:
    await group.close_group(db, user.id)


@router.delete("/cart/friends/{person_id}/{dish_id}", status_code=204)
async def remove_friend_item(person_id: Id, dish_id: Id, user: CurrentUser, db: Db) -> None:
    await group.remove_friend_item(db, user.id, person_id, dish_id)


# ---- For friends with the link. No login: the code is the key ----


@router.post("/group/{code}/menu")
async def read_menu(code: Id, friend: Friend, request: Request, db: Db) -> GroupMenu:
    # POST, because allergies are health data and must not end up in a web address.
    friend_limit.check(client_address(request))
    return await group.group_menu(db, code, friend)


@router.put("/group/{code}/items")
async def choose(code: Id, body: FriendItem, request: Request, db: Db) -> GroupMenu:
    friend_limit.check(client_address(request))
    await group.set_friend_item(db, code, body.friend, body.dish_id, body.quantity)
    return await group.group_menu(db, code, body.friend)
