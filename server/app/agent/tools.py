"""The agent's tools. The same functions back the in-app agent and the MCP server.

There is deliberately no tool that takes SQL. The agent can learn what exists
(``list_metrics``, ``describe_metric``, ``list_dimension_values``), ask questions
(``run_semantic_query``) and build or change the user's dashboard (``get_dashboard``,
``propose_dashboard``, ``patch_dashboard``). Every one of them runs as the signed-in user,
so row-level access applies to all of them.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.errors import AppError, SpecError
from app.dashboards.patch import PATCH_OPS, apply_patch
from app.dashboards.spec import Dashboard, render, validate_spec
from app.dashboards.store import DashboardStore
from app.semantic.compiler import check_metric
from app.semantic.layer import SemanticLayer
from app.semantic.model import User
from app.semantic.query import SemanticQuery

MAX_ROWS_TO_MODEL = 60


def _inline_refs(schema: dict) -> dict:
    """Pydantic puts shared models in ``$defs``; inline them so every tool schema is
    self-contained and easy to read."""
    defs = schema.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(copy.deepcopy(defs[node["$ref"].split("/")[-1]]))
            # "title" is noise; "discriminator" only maps to the $defs we just inlined.
            return {k: walk(v) for k, v in node.items() if k not in ("title", "discriminator")}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


def _schema(model: type[BaseModel] | Any, key: str) -> dict:
    inner = model.model_json_schema() if isinstance(model, type) else model.json_schema()
    return {
        "type": "object",
        "properties": {key: _inline_refs(inner)},
        "required": [key],
        "additionalProperties": False,
    }


TOOLS: list[dict] = [
    {
        "name": "list_metrics",
        "description": "List every governed metric and dimension in the semantic layer, which "
        "dimensions each metric can be broken down by, the time grains and ranges, the date "
        "range of the data, and what the current user is allowed to see. Call this first if "
        "you are unsure what exists.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "describe_metric",
        "description": "Full definition of one metric: what it means, how it is calculated, and "
        "what it can be broken down by. For a name that is not defined, returns an error with "
        "the closest defined metrics.",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Metric name."}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_dimension_values",
        "description": "The values of one dimension that the current user can see, e.g. the "
        "states or channels. Use it to spell filter values exactly.",
        "input_schema": {
            "type": "object",
            "properties": {"dimension": {"type": "string"}},
            "required": ["dimension"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_semantic_query",
        "description": "Answer a question with numbers. Takes a semantic query (metrics, "
        "dimensions, filters, grain, time range, compare), compiles it to SQL in the semantic "
        "layer with the user's row-level access applied, runs it and returns the rows and the "
        "SQL. There is no way to send SQL directly.",
        "input_schema": _schema(SemanticQuery, "query"),
    },
    {
        "name": "get_dashboard",
        "description": "The current user's saved dashboard spec (or null if they have none).",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "propose_dashboard",
        "description": "Create or replace the user's whole dashboard. Every widget is bound to "
        "one semantic query. Widget types: kpi (one metric, no dimensions/grain, optional "
        "compare), line (needs a grain; at most one dimension), bar (exactly one dimension, no "
        "grain), table. The spec is validated and every query compiled for this user before it "
        "is saved; errors come back as a tool error to fix.",
        "input_schema": _schema(Dashboard, "dashboard"),
    },
    {
        "name": "patch_dashboard",
        "description": "Change the user's existing dashboard with a list of operations "
        "(set_title, add_widget, remove_widget, update_widget, move_widget, set_filter, "
        "remove_filter, set_grain, set_time_range). Prefer this to propose_dashboard for "
        "follow-ups like 'make it weekly' or 'only Maharashtra'. All-or-nothing.",
        "input_schema": _schema(PATCH_OPS, "ops"),
    },
]
TOOL_NAMES = [t["name"] for t in TOOLS]


@dataclass
class ToolCall:
    name: str
    input: dict
    ok: bool
    summary: str
    result: Any = None


@dataclass
class Toolbox:
    """The tools, bound to one user (from the session, never from the model)."""

    layer: SemanticLayer
    store: DashboardStore
    user: User
    request: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    dashboard_changed: bool = False

    def run(self, name: str, args: dict) -> tuple[bool, str]:
        """Run one tool. Returns (ok, text for the model). Never raises for expected errors."""
        try:
            if name not in TOOL_NAMES:
                raise AppError(f"Unknown tool {name!r}. Tools: {', '.join(TOOL_NAMES)}.")
            result, summary = getattr(self, f"_{name}")(**args)
            self.calls.append(ToolCall(name, args, True, summary, result))
            return True, json.dumps(result, default=str)
        except ValidationError as exc:
            message = "Invalid input: " + "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:8]
            )
        except (AppError, TypeError) as exc:
            message = str(exc)
        self.calls.append(ToolCall(name, args, False, message.splitlines()[0][:200]))
        return False, message

    # --- Tools ---------------------------------------------------------------------

    def _list_metrics(self) -> tuple[dict, str]:
        ctx = self.layer.context
        catalog = self.layer.model.catalog()
        catalog["data_range"] = {"start": str(ctx.min_date), "end": str(ctx.max_date)}
        catalog["user"] = {
            "id": self.user.id,
            "name": self.user.name,
            "role": self.user.role,
            "access": self.user.access_summary(),
        }
        return (
            catalog,
            f"{len(catalog['metrics'])} metrics, {len(catalog['dimensions'])} dimensions",
        )

    def _describe_metric(self, name: str) -> tuple[dict, str]:
        model = self.layer.model
        check_metric(model, name)
        m = model.metrics[name]
        if m.is_base:
            formula = f"SUM({m.sql})" if m.type == "sum" else f"COUNT(DISTINCT {m.sql})"
            fact = model.facts[m.fact]  # type: ignore[index]
            formula += f" over {fact.table}" + (f" where {fact.where}" if fact.where else "")
        elif m.type == "ratio":
            formula = f"{m.numerator} / {m.denominator}"
        else:
            formula = f"{m.of} this period / {m.of} previous period - 1"
        info = {
            "name": name,
            "label": m.label,
            "description": m.description,
            "format": m.format,
            "formula": formula,
            "dimensions": model.dimensions_for(name),
            "synonyms": m.synonyms,
        }
        return info, formula

    def _list_dimension_values(self, dimension: str) -> tuple[dict, str]:
        values = self.layer.dimension_values(dimension, self.user)
        return {"dimension": dimension, "values": values}, f"{len(values)} values"

    def _run_semantic_query(self, query: dict) -> tuple[dict, str]:
        q = SemanticQuery.model_validate(query)
        result = self.layer.run(q, self.user).to_dict()
        rows = result["rows"]
        if len(rows) > MAX_ROWS_TO_MODEL:
            result["rows"] = rows[:MAX_ROWS_TO_MODEL]
            result["truncated"] = f"showing {MAX_ROWS_TO_MODEL} of {len(rows)} rows"
        return result, f"{len(rows)} rows"

    def _get_dashboard(self) -> tuple[dict | None, str]:
        record = self.store.load(self.user.id)
        if record is None:
            return None, "no dashboard yet"
        return record.dashboard.model_dump(mode="json"), f"{len(record.dashboard.widgets)} widgets"

    def _save(self, spec: Dashboard, changes: list[str]) -> dict:
        validate_spec(spec, self.layer, self.user)
        self.store.save(self.user.id, spec, self.request, changes)
        self.dashboard_changed = True
        # Show the agent what the widgets now contain, so it can describe them truthfully.
        preview = []
        for item in render(spec, self.layer, self.user):
            data = item.get("data") or {}
            preview.append(
                {
                    "id": item["widget"]["id"],
                    "title": item["widget"]["title"],
                    "rows": data.get("row_count"),
                    "first_rows": (data.get("rows") or [])[:3],
                    "notes": data.get("notes"),
                    "error": item.get("error"),
                }
            )
        return {"saved": True, "changes": changes, "widgets": preview}

    def _propose_dashboard(self, dashboard: dict) -> tuple[dict, str]:
        spec = Dashboard.model_validate(dashboard)
        result = self._save(spec, [f"New dashboard {spec.title!r} ({len(spec.widgets)} widgets)."])
        return result, f"saved {len(spec.widgets)} widgets"

    def _patch_dashboard(self, ops: list) -> tuple[dict, str]:
        record = self.store.load(self.user.id)
        if record is None:
            raise SpecError("This user has no dashboard yet; use propose_dashboard first.")
        parsed = PATCH_OPS.validate_python(ops)
        spec, changes = apply_patch(record.dashboard, parsed)
        result = self._save(spec, changes)
        return result, "; ".join(changes)
