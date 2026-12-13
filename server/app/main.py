"""FastAPI app: the users, their dashboards, and the agent that edits them.

    uv run uvicorn app.main:app --port 8010

On startup it builds the warehouse if there is none (a few seconds) and gives every demo
user their starting dashboard. "Who is asking" is the ``user_id`` in the path, which
stands in for a real login; everything after that runs as that user.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.container import build_agent, build_layer, ensure_warehouse, seed_dashboards
from app.core.config import get_settings
from app.core.errors import AccessDeniedError, AppError, LLMError
from app.core.logging import setup_logging
from app.dashboards.spec import describe_metric_formats, render
from app.dashboards.store import DashboardStore
from app.llm.scripted import ScriptedLLM
from app.semantic.query import SemanticQuery

settings = get_settings()
setup_logging(settings.log_level)
logger = logging.getLogger(__name__)
state: dict = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_warehouse(settings)
    layer = build_layer(settings)
    store = DashboardStore(settings.dashboards_dir)
    seeded = seed_dashboards(layer, store, only_missing=True)
    if seeded:
        logger.info("Seeded dashboards: %s", seeded)
    state.update(layer=layer, store=store, agent=build_agent(settings, layer))
    yield


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AppError)
def app_error(_: Request, exc: AppError) -> JSONResponse:
    status = (
        403 if isinstance(exc, AccessDeniedError) else 502 if isinstance(exc, LLMError) else 400
    )
    return JSONResponse({"detail": str(exc)}, status_code=status)


class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


def _user(user_id: str):
    layer = state["layer"]
    if user_id not in layer.users:
        raise HTTPException(404, f"No user {user_id!r}.")
    return layer.users[user_id]


def _view(user_id: str) -> dict:
    layer, store = state["layer"], state["store"]
    user = _user(user_id)
    record = store.load(user_id)
    if record is None:
        return {"user": user_id, "dashboard": None, "widgets": [], "history": []}
    return {
        "user": user_id,
        "dashboard": record.dashboard.model_dump(mode="json"),
        "widgets": render(record.dashboard, layer, user),
        "formats": describe_metric_formats(layer, record.dashboard),
        "history": [h.model_dump() for h in record.history],
        "updated_at": record.updated_at,
        "can_undo": bool(record.versions),
    }


@app.get("/api/health")
def health() -> dict:
    ctx = state["layer"].context
    return {
        "ok": True,
        "llm": settings.llm,
        "model": settings.anthropic_model if settings.llm == "anthropic" else "scripted",
        "data": {"start": str(ctx.min_date), "end": str(ctx.max_date)},
    }


@app.get("/api/users")
def users() -> list[dict]:
    return [
        {
            "id": u.id,
            "name": u.name,
            "role": u.role,
            "focus": u.focus,
            "access": u.access_summary(),
            "first_request": u.first_request,
        }
        for u in state["layer"].users.values()
    ]


@app.get("/api/catalog")
def catalog() -> dict:
    return state["layer"].model.catalog()


@app.get("/api/users/{user_id}/dashboard")
def dashboard(user_id: str) -> dict:
    return _view(user_id)


@app.get("/api/users/{user_id}/suggestions")
def suggestions(user_id: str) -> list[str]:
    _user(user_id)
    return ScriptedLLM().prompts_for(user_id)


@app.post("/api/users/{user_id}/chat")
def chat(user_id: str, body: ChatBody) -> dict:
    _user(user_id)
    reply = state["agent"].chat(user_id, body.message)
    return {"reply": asdict(reply), "view": _view(user_id)}


@app.post("/api/users/{user_id}/undo")
def undo(user_id: str) -> dict:
    _user(user_id)
    if state["store"].undo(user_id) is None:
        raise HTTPException(409, "Nothing to undo.")
    return _view(user_id)


@app.post("/api/users/{user_id}/reset")
def reset(user_id: str) -> dict:
    _user(user_id)
    store = state["store"]
    store.delete(user_id)
    seed_dashboards(state["layer"], store, only_missing=True)
    return _view(user_id)


@app.post("/api/users/{user_id}/query")
def query(user_id: str, body: SemanticQuery) -> dict:
    """Run one semantic query as this user (what the agent's run_semantic_query does)."""
    return state["layer"].run(body, _user(user_id)).to_dict()
