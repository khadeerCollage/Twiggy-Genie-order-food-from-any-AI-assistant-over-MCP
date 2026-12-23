"""Check that TWIGGY_DATABASE_URL works. Run from backend/: python -m scripts.check_db

Prints the region and version, never the password.
"""

import asyncio
import sys
import time

from sqlalchemy import text

from app.config import settings
from app.db import create_engine, to_asyncpg_url


async def main() -> None:
    if not settings.database_url:
        sys.exit("TWIGGY_DATABASE_URL is empty. Paste Neon's connection string into backend/.env.")
    try:
        host = to_asyncpg_url(settings.database_url).host or ""
    except Exception:
        sys.exit("TWIGGY_DATABASE_URL is not a valid connection string. It should start with postgresql://")

    print("Singapore region:", "yes" if "ap-southeast-1" in host else "NO")
    print("Direct connection:", "NO, this is the pooled address" if "-pooler" in host else "yes")

    engine = create_engine(settings.database_url)
    try:
        start = time.perf_counter()
        async with engine.connect() as connection:
            version = await connection.scalar(text("show server_version"))
        print(f"Connected to Postgres {version} in {time.perf_counter() - start:.1f} s")
    except Exception as error:
        # Only the type: the full message could include connection details.
        sys.exit(f"Could not connect ({type(error).__name__}).")
    finally:
        await engine.dispose()


# Only when run as a script, never when another file imports this one.
if __name__ == "__main__":
    asyncio.run(main())
