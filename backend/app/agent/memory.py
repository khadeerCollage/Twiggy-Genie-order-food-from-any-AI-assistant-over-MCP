"""What Genie remembers between messages, in the database."""

from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.constraints import Constraints
from app.models import Chat, ChatMessage

HISTORY = 10  # messages sent to the AI. Older ones cost money and rarely matter.


@dataclass
class TurnStart:
    history: list[dict]
    awaiting_confirmation: str | None
    just_asked: bool
    price_limit: int | None
    last_offer: str | None


async def start_turn(db: AsyncSession, user_id: int, message: str, constraints: Constraints) -> TurnStart:
    """Save the user's message, and take the pending "yes" out of memory.

    It is cleared before anything else happens. So whatever this message turns
    out to be, an old preview can never be confirmed by a later "yes".
    """
    await db.execute(insert(Chat).values(user_id=user_id, just_asked=False).on_conflict_do_nothing())
    chat = await db.get(Chat, user_id, with_for_update=True)
    awaiting, just_asked, last_offer = chat.awaiting_confirmation, chat.just_asked, chat.last_offer
    chat.awaiting_confirmation, chat.just_asked, chat.last_offer = None, False, None
    if constraints.price_limit or constraints.removes_price_limit:
        chat.price_limit = constraints.price_limit
    history = await read_messages(db, user_id, HISTORY)
    db.add(ChatMessage(user_id=user_id, role="user", content=message))
    await db.commit()
    return TurnStart(history, awaiting, just_asked, chat.price_limit, last_offer)


async def finish_turn(
    db: AsyncSession,
    user_id: int,
    reply: str,
    *,
    awaiting: str | None,
    just_asked: bool,
    last_offer: str | None,
    limit_used: bool,
) -> None:
    chat = await db.get(Chat, user_id, with_for_update=True)
    chat.awaiting_confirmation, chat.just_asked, chat.last_offer = awaiting, just_asked, last_offer
    if limit_used:
        # "Under 300" is about finding the dish. Once an order within it was
        # shown, "make it two" must be allowed to cost more. The user still sees
        # every new total before saying yes.
        chat.price_limit = None
    if reply:
        db.add(ChatMessage(user_id=user_id, role="assistant", content=reply))
    await db.commit()


async def read_messages(db: AsyncSession, user_id: int, limit: int) -> list[dict]:
    query = select(ChatMessage).where(ChatMessage.user_id == user_id).order_by(ChatMessage.id.desc()).limit(limit)
    newest_first = (await db.scalars(query)).all()
    return [{"role": message.role, "content": message.content} for message in reversed(newest_first)]


async def forget(db: AsyncSession, user_id: int) -> None:
    await db.execute(delete(ChatMessage).where(ChatMessage.user_id == user_id))
    await db.execute(delete(Chat).where(Chat.user_id == user_id))
    await db.commit()
