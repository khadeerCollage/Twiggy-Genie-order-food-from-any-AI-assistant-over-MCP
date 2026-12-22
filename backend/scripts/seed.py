"""Create the tables and load the dataset. Run from backend/: python -m scripts.seed

Safe to run again: existing restaurants and dishes are updated, not duplicated,
and users, carts and orders are left alone.
"""

import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.config import settings
from app.db import create_engine
from app.models import Base, Dish, Restaurant

DATA = Path(__file__).parent.parent / "data"
BATCH = 500  # rows per INSERT; Postgres allows at most 32,767 values in one


def load(name: str) -> list[dict]:
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


async def upsert(connection, model, rows: list[dict]) -> None:
    for start in range(0, len(rows), BATCH):
        statement = insert(model).values(rows[start : start + BATCH])
        new_values = {column: statement.excluded[column] for column in rows[0] if column != "id"}
        await connection.execute(statement.on_conflict_do_update(index_elements=["id"], set_=new_values))


async def main() -> None:
    if not settings.database_url:
        sys.exit("TWIGGY_DATABASE_URL is empty.")
    restaurants, dishes = load("restaurants"), load("dishes")

    engine = create_engine(settings.database_url)
    try:
        # One transaction: either everything loads or nothing does.
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await upsert(connection, Restaurant, restaurants)
            await upsert(connection, Dish, dishes)
            for model, rows in ((Restaurant, restaurants), (Dish, dishes)):
                count = await connection.scalar(select(func.count()).select_from(model))
                if count != len(rows):
                    raise RuntimeError(f"{model.__tablename__}: expected {len(rows)}, found {count}")
                print(f"{model.__tablename__}: {count}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
