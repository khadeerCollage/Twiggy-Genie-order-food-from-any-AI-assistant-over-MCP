from app.config import Settings


def test_another_projects_database_url_is_ignored(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://someone-elses-database/x")
    monkeypatch.delenv("TWIGGY_DATABASE_URL", raising=False)
    assert Settings(_env_file=None).database_url == ""
