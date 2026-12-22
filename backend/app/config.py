"""Settings read from environment variables (or backend/.env on a laptop)."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Every name starts with TWIGGY_. A real environment variable beats .env, so
    # a plain DATABASE_URL left on a laptop by another project would silently
    # point us at that project's database.
    model_config = SettingsConfigDict(env_prefix="TWIGGY_", env_file=".env", extra="ignore")

    # TWIGGY_DATABASE_URL: Neon's connection string, pasted exactly as Neon shows it.
    database_url: str = ""

    # TWIGGY_PROBE_TOKEN: Phase 0 only. Empty means the test token is switched off.
    probe_token: str = ""


settings = Settings()
