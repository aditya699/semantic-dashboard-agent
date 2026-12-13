"""Wire settings to the concrete parts. One place to swap the model, the store or the data."""

from __future__ import annotations

import logging

from app.agent.harness import DashboardAgent
from app.core.config import Settings, get_settings
from app.dashboards.store import DashboardStore
from app.llm.base import LLM
from app.llm.scripted import ScriptedLLM
from app.semantic.layer import SemanticLayer
from app.warehouse.generate import build_warehouse

logger = logging.getLogger(__name__)


def ensure_warehouse(settings: Settings) -> None:
    """Build the DuckDB warehouse on first run (a few seconds)."""
    if not settings.warehouse_path.exists():
        logger.info("No warehouse yet; generating %s", settings.warehouse_path)
        build_warehouse(
            settings.warehouse_path, settings.warehouse_customers, settings.warehouse_seed
        )


def build_layer(settings: Settings) -> SemanticLayer:
    return SemanticLayer.from_files(
        settings.semantic_model_path, settings.users_path, settings.warehouse_path
    )


def build_llm(settings: Settings) -> LLM:
    if settings.llm == "fake":
        return ScriptedLLM()
    from app.llm.anthropic_client import AnthropicLLM

    key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else None
    return AnthropicLLM(
        model=settings.anthropic_model,
        effort=settings.anthropic_effort,
        fallbacks=settings.anthropic_fallbacks,
        api_key=key or None,
    )


def build_agent(
    settings: Settings | None = None, layer: SemanticLayer | None = None
) -> DashboardAgent:
    settings = settings or get_settings()
    layer = layer or build_layer(settings)
    return DashboardAgent(
        build_llm(settings),
        layer,
        DashboardStore(settings.dashboards_dir),
        settings.max_agent_turns,
    )


def seed_dashboards(
    layer: SemanticLayer, store: DashboardStore, only_missing: bool = True
) -> dict[str, str]:
    """Give every demo user the dashboard their first request builds.

    Always uses the scripted model, so the starting dashboards are the same on every
    machine and need no API key, whichever model answers the follow-ups.
    """
    agent = DashboardAgent(ScriptedLLM(), layer, store)
    done: dict[str, str] = {}
    for user in layer.users.values():
        if only_missing and store.load(user.id) is not None:
            continue
        store.delete(user.id)
        reply = agent.chat(user.id, user.first_request)
        done[user.id] = "ok" if reply.dashboard_changed else f"FAILED: {reply.reply[:200]}"
    return done
