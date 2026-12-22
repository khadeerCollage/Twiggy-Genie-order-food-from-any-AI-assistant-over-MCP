"""The chat with Genie, streamed as server-sent events (SSE)."""

import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.agent import memory
from app.agent.genie import Genie
from app.agent.llm import Conversation
from app.deps import CurrentUser, Db, request_token
from app.models import Chat
from app.schemas import ChatIn
from app.services.rate_limit import RateLimit

router = APIRouter(prefix="/api")
logger = logging.getLogger("uvicorn.error")

# Seconds. If nothing at all arrives for 12 seconds, the browser knows the line is dead and reconnects.
HEARTBEAT = 4

user_limit = RateLimit(limit=20, seconds=60)
# Every message costs money, and anyone can make a test user. This caps the day.
daily_limit = RateLimit(3000, 86_400, "Genie has reached today's limit. You can still order with the slip.")

# Users with an answer on the way. Two at once would mix up the conversation.
# A plain set is enough because we run one process.
answering: set[int] = set()
running: set[asyncio.Task] = set()  # keeps tasks alive until they finish


@router.post("/chat")
async def chat(body: ChatIn, request: Request, user: CurrentUser) -> StreamingResponse:
    if user.id in answering:
        raise HTTPException(409, "Genie is still answering your last message.")
    user_limit.check(str(user.id))
    daily_limit.check("everyone")

    answering.add(user.id)
    events: asyncio.Queue[dict | None] = asyncio.Queue()
    # The turn runs on its own. If the browser goes away, it still finishes and
    # is saved, so an order can never be left half done.
    turn = asyncio.create_task(run_turn(request.app, user.id, request_token(request), body.message, events))
    running.add(turn)
    turn.add_done_callback(running.discard)
    return StreamingResponse(stream(events), media_type="text/event-stream")


async def run_turn(app, user_id: int, token: str, message: str, events: asyncio.Queue) -> None:
    conversation = Conversation()
    try:
        await Genie(app, user_id, token, events.put_nowait, conversation).handle(message)
    except Exception:
        logger.exception("Genie's turn failed")
        events.put_nowait({"type": "error", "message": "Something went wrong on our side. Please try again."})
    finally:
        await conversation.close()
        answering.discard(user_id)
        events.put_nowait(None)


async def stream(events: asyncio.Queue):
    yield ": open\n\n"  # sent at once, so the browser and proxies know we are here
    while True:
        try:
            event = await asyncio.wait_for(events.get(), HEARTBEAT)
        except TimeoutError:
            yield ": still working\n\n"
            continue
        if event is None:
            return
        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.get("/chat")
async def read_chat(user: CurrentUser, db: Db) -> dict:
    """The conversation so far, and whether Genie is waiting for a yes."""
    chat = await db.get(Chat, user.id)
    messages = await memory.read_messages(db, user.id, limit=50)
    return {
        "messages": messages,
        "waiting_for_yes": bool(chat and chat.awaiting_confirmation),
        "answering": user.id in answering,  # the page was reloaded while Genie was working
    }


@router.delete("/chat", status_code=204)
async def new_chat(user: CurrentUser, db: Db) -> None:
    """Start over. The cart stays as it is."""
    if user.id in answering:
        raise HTTPException(409, "Genie is still answering your last message.")
    await memory.forget(db, user.id)
