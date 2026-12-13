"""Application settings, loaded from environment variables and ``server/.env``.

Every tunable lives here so the rest of the code never reads ``os.environ`` directly.
See ``server/.env.example`` for the documented list. What the metrics mean lives in
``app/config/semantic_model.yaml`` and who may see what lives in ``app/config/users.yaml``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parents[2]
"""Absolute path of the ``server/`` folder, so relative paths work from any cwd."""

CONFIG_DIR = SERVER_DIR / "app" / "config"

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    """Typed configuration for the whole backend."""

    model_config = SettingsConfigDict(
        env_file=SERVER_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- App -----------------------------------------------------------------
    app_name: str = "Semantic Dashboard Agent"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5188,http://127.0.0.1:5188"

    # --- Paths ---------------------------------------------------------------
    data_dir: Path = SERVER_DIR / "data"
    semantic_model_path: Path = CONFIG_DIR / "semantic_model.yaml"
    users_path: Path = CONFIG_DIR / "users.yaml"

    # --- Warehouse -----------------------------------------------------------
    # Customers acquired over the two years. ~40k customers -> ~110k orders, a few seconds.
    warehouse_customers: int = 40_000
    warehouse_seed: int = 11

    # --- LLM -----------------------------------------------------------------
    # fake      = offline: replays the scripted responses in app/llm/scripted/ (no key).
    # anthropic = Claude drives the agent loop (needs a key or `ant auth login`).
    llm: Literal["fake", "anthropic"] = "fake"
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-sonnet-5-5"
    anthropic_effort: Effort = "medium"
    # "default" = let the API retry a declined request on its default fallback model.
    # Leave empty to turn server-side fallbacks off.
    anthropic_fallbacks: str = "default"
    max_agent_turns: int = 12

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def warehouse_path(self) -> Path:
        return self.data_dir / "warehouse.duckdb"

    @property
    def dashboards_dir(self) -> Path:
        return self.data_dir / "dashboards"


@lru_cache
def get_settings() -> Settings:
    return Settings()
