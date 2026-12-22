"""Phase 0 only: checks that cookies, headers and streams survive Vercel -> Render.

Delete this file once the live link has passed.
"""

import asyncio
import json
import time

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/api/probe")

COOKIE = "twiggy_probe"


@router.post("/cookie")
async def set_cookie(response: Response):
    response.set_cookie(COOKIE, "works", max_age=600, httponly=True, secure=True, samesite="lax")
    return {"set": True}


@router.get("/echo")
async def echo(request: Request):
    """Say what reached the backend. Never returns the Authorization value itself."""
    return {
        "cookie_arrived": request.cookies.get(COOKIE) == "works",
        "authorization_arrived": "authorization" in request.headers,
        "host": request.headers.get("host"),
        "forwarded_host": request.headers.get("x-forwarded-host"),
    }


@router.get("/stream")
async def stream(seconds: int = 5, every: float = 1.0):
    """Send one event every `every` seconds, for `seconds` seconds."""
    seconds = min(seconds, 180)
    every = max(every, 0.5)

    async def events():
        start = time.monotonic()
        while (elapsed := time.monotonic() - start) < seconds:
            yield f"data: {json.dumps({'elapsed': round(elapsed, 1)})}\n\n"
            await asyncio.sleep(every)
        yield 'data: {"done": true}\n\n'

    return StreamingResponse(events(), media_type="text/event-stream")
