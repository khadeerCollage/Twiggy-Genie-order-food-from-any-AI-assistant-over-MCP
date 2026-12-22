from app.db import to_asyncpg_url


def test_neon_url_is_converted_for_asyncpg():
    url = to_asyncpg_url(" postgresql://user:p%40ss@ep-x.aws.neon.tech/neondb?sslmode=require&channel_binding=require\n")
    assert url.drivername == "postgresql+asyncpg"
    assert (url.host, url.database, url.password) == ("ep-x.aws.neon.tech", "neondb", "p@ss")
    assert not url.query
