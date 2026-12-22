"""Read and change your own profile."""

from fastapi import APIRouter

from app.deps import CurrentUser, Db, PeopleOnly
from app.schemas import Profile, ProfileUpdate
from app.services.users import update_profile

router = APIRouter(prefix="/api")


@router.get("/profile")
async def read_profile(user: CurrentUser) -> Profile:
    return Profile.model_validate(user)


@router.put("/profile", dependencies=[PeopleOnly])
async def change_profile(body: ProfileUpdate, user: CurrentUser, db: Db) -> Profile:
    await update_profile(db, user, body.model_dump())
    await db.commit()
    return Profile.model_validate(user)
