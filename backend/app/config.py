"""Settings read from environment variables (or backend/.env on a laptop)."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Every name starts with TWIGGY_. A real environment variable beats .env, so
    # a plain DATABASE_URL left on a laptop by another project would silently
    # point us at that project's database.
    model_config = SettingsConfigDict(env_prefix="TWIGGY_", env_file=".env", extra="ignore")

    # TWIGGY_DATABASE_URL: Neon's connection string, pasted exactly as Neon shows it.
    database_url: str = ""

    # TWIGGY_CLAUDE_API_KEY: from platform.claude.com. Genie's main AI.
    claude_api_key: str = ""
    # TWIGGY_CLAUDE_WORKSPACE_ID: only for a key that belongs to the whole organisation, not to one workspace.
    claude_workspace_id: str = ""
    claude_model: str = "claude-haiku-5-5"
    claude_effort: str = "medium"  # how much it thinks: low, medium or high

    # TWIGGY_GEMINI_API_KEY: from aistudio.google.com. The free backup, or the main AI without a Claude key.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_backup_model: str = "gemini-3.1-flash-lite"

    # TWIGGY_OPENROUTER_API_KEY: optional. Used only when the others fail.
    openrouter_api_key: str = ""
    openrouter_model: str = "z-ai/glm-5.3:free"


settings = Settings()
