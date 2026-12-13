"""The semantic layer as an MCP server, for Claude Code, Cursor, Codex or any MCP client.

This is the "the company pays for Claude Code" path: instead of the in-app agent, the
employee's own coding agent connects here and gets the same governed tools, nothing more.
No SQL tool, the same row-level access, the same dashboard store (so a dashboard built
from Claude Code shows up in the web app).

    uv run python -m app.mcp_server              # stdio; the client starts this for you

Who is asking: ``SDA_USER`` (default ``riya``). In a company this comes from the user's
login token, not an environment variable; see docs/connect-claude-code.md.

Logs go to stderr; stdout carries the MCP protocol.
"""

from __future__ import annotations

import json
import os
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from app.agent.tools import Toolbox
from app.container import build_layer, ensure_warehouse
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.dashboards.patch import PatchOp
from app.dashboards.spec import Dashboard
from app.dashboards.store import DashboardStore
from app.semantic.query import SemanticQuery

INSTRUCTIONS = """\
Governed data for Haldi & Hive (a fictional D2C brand). Ask questions and build the \
user's dashboard only through these tools; there is no SQL access. Call list_metrics \
first. If a metric is not defined, tell the user and offer the closest defined ones. \
Row-level access is enforced for the signed-in user; never try to work around it."""

mcp = FastMCP("semantic-dashboard", instructions=INSTRUCTIONS)
_toolbox: Toolbox | None = None


def toolbox() -> Toolbox:
    global _toolbox
    if _toolbox is None:
        settings = get_settings()
        ensure_warehouse(settings)
        layer = build_layer(settings)
        user = layer.user(os.environ.get("SDA_USER", "riya"))
        _toolbox = Toolbox(layer, DashboardStore(settings.dashboards_dir), user, request="via MCP")
    return _toolbox


def _call(name: str, args: dict[str, Any]) -> str:
    ok, output = toolbox().run(name, args)
    if not ok:
        raise ValueError(output)  # FastMCP returns this as an error result
    return output


@mcp.tool()
def list_metrics() -> str:
    """Every governed metric and dimension, what each metric can be broken down by, the time
    grains and ranges, the data's date range, and what the signed-in user may see."""
    return _call("list_metrics", {})


@mcp.tool()
def describe_metric(name: str) -> str:
    """Full definition of one metric. For an undefined name, an error naming the closest
    defined metrics."""
    return _call("describe_metric", {"name": name})


@mcp.tool()
def list_dimension_values(dimension: str) -> str:
    """The values of one dimension the signed-in user can see (e.g. states, channels)."""
    return _call("list_dimension_values", {"dimension": dimension})


@mcp.tool()
def run_semantic_query(query: SemanticQuery) -> str:
    """Answer a question with numbers: metrics, dimensions, filters, grain, time range,
    compare. Compiled to SQL by the semantic layer with row-level access applied; the
    result includes the SQL that ran."""
    return _call("run_semantic_query", {"query": query.model_dump(mode="json")})


@mcp.tool()
def get_dashboard() -> str:
    """The signed-in user's saved dashboard spec, or null."""
    return _call("get_dashboard", {})


@mcp.tool()
def propose_dashboard(dashboard: Dashboard) -> str:
    """Create or replace the user's dashboard. Widgets: kpi (one metric, no dimensions or
    grain), line (needs a grain, at most one dimension), bar (one dimension, no grain),
    table. Validated and compiled for this user before saving."""
    return _call("propose_dashboard", {"dashboard": dashboard.model_dump(mode="json")})


@mcp.tool()
def patch_dashboard(
    ops: Annotated[list[PatchOp], Field(description="Operations, applied all-or-nothing.")],
) -> str:
    """Change the user's dashboard: set_title, add_widget, remove_widget, update_widget,
    move_widget, set_filter, remove_filter, set_grain, set_time_range."""
    return _call("patch_dashboard", {"ops": [json.loads(op.model_dump_json()) for op in ops]})


def main() -> None:
    setup_logging("WARNING")
    mcp.run()  # stdio


if __name__ == "__main__":
    main()
