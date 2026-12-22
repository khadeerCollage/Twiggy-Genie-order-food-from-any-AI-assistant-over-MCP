"""The order-status simulator.

There is no background job. An order's status is worked out from how long ago
it was placed, so it is always right, even if the server slept or restarted.
A whole delivery takes 5 minutes, so it can be watched in a demo.
"""

from datetime import datetime, timedelta

# (status, seconds after the order was placed)
STAGES = (
    ("PLACED", 0),
    ("ACCEPTED", 30),
    # Long on purpose: a slow AI assistant gets 3 minutes to cancel.
    ("PREPARING", 180),
    ("OUT_FOR_DELIVERY", 240),
    ("DELIVERED", 300),
)
CANCEL_WINDOW = timedelta(seconds=180)  # until the kitchen starts


def status_at(placed_at: datetime, cancelled_at: datetime | None, now: datetime) -> str:
    if cancelled_at:
        return "CANCELLED"
    elapsed = (now - placed_at).total_seconds()
    reached = [status for status, starts in STAGES if elapsed >= starts]
    return reached[-1] if reached else "PLACED"


def can_cancel(placed_at: datetime, cancelled_at: datetime | None, now: datetime) -> bool:
    return cancelled_at is None and now < placed_at + CANCEL_WINDOW
