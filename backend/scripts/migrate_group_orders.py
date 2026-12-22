"""One-time change for databases made before group orders. A new database doesn't need it.

    python -m scripts.migrate_group_orders

Safe to run twice, and safe while the old version of the app is still running:
every new column has a default, so old code simply never sees it.
"""

import asyncio

from sqlalchemy import text

from app.db import get_engine
from app.models import Base

STEPS = (
    "ALTER TABLE cart_items ADD COLUMN IF NOT EXISTS person_id varchar NOT NULL DEFAULT ''",
    "ALTER TABLE cart_items ADD COLUMN IF NOT EXISTS person_name varchar NOT NULL DEFAULT ''",
    "ALTER TABLE cart_items ADD COLUMN IF NOT EXISTS person_diet varchar",
    "ALTER TABLE cart_items ADD COLUMN IF NOT EXISTS person_allergens varchar[] NOT NULL DEFAULT '{}'",
    # Two people may now want the same dish.
    "ALTER TABLE cart_items DROP CONSTRAINT cart_items_pkey, ADD PRIMARY KEY (user_id, dish_id, person_id)",
)


async def main() -> None:
    async with get_engine().begin() as connection:  # all steps or none
        for step in STEPS:
            await connection.execute(text(step))
        await connection.run_sync(Base.metadata.create_all)  # the new group_links table
        rows = await connection.scalar(text("SELECT count(*) FROM cart_items"))
    await get_engine().dispose()
    print(f"Done. {rows} cart rows kept.")


if __name__ == "__main__":
    asyncio.run(main())
