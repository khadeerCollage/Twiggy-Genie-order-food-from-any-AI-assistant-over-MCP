"""Health check for Render and the uptime monitors."""

from fastapi import APIRouter

router = APIRouter()


# HEAD as well as GET, because some monitors send HEAD.
# It must never touch the database: a ping every 5 minutes would keep Neon awake
# and use up its free hours.
@router.api_route("/healthz", methods=["GET", "HEAD"])
async def healthz():
    return {"ok": True}
