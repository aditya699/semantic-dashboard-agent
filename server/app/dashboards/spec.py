"""The dashboard spec: what the agent produces and the client renders.

A dashboard is a list of widgets, and every widget is bound to one semantic query. The
client draws it generically (a KPI tile, a line, a bar, a table), so the agent never
writes UI code, and every number on screen can be traced to a governed metric.

``validate_spec`` checks the shape rules below *and* compiles every widget's query for
the dashboard's owner, so a spec that names an undefined metric, or reaches outside the
owner's row-level access, is rejected before it is saved.

=========  ==========================================================================
widget     rules
=========  ==========================================================================
kpi        one metric, no dimensions, no grain; ``compare`` shows the change
line       a grain; at most one dimension (one line per value); with a dimension,
           one metric, otherwise up to three
bar        exactly one dimension, no grain, up to two metrics
table      anything the semantic layer can answer
=========  ==========================================================================
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import AppError, SpecError
from app.semantic.layer import SemanticLayer
from app.semantic.model import User
from app.semantic.query import Filter, SemanticQuery, TimeRange

MAX_WIDGETS = 12
WidgetType = Literal["kpi", "line", "bar", "table"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Widget(Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$", description="Short unique id.")
    type: WidgetType
    title: str = Field(min_length=1, max_length=80)
    query: SemanticQuery
    note: str | None = Field(
        default=None, max_length=200, description="One line on why this widget is here."
    )


class Dashboard(Strict):
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    filters: list[Filter] = Field(
        default_factory=list, description="Applied to every widget that can take them."
    )
    time_range: TimeRange | None = Field(
        default=None, description="Default for widgets that do not set their own."
    )
    widgets: list[Widget] = Field(min_length=1, max_length=MAX_WIDGETS)


def effective_query(
    widget: Widget, dashboard: Dashboard, layer: SemanticLayer
) -> tuple[SemanticQuery, list[str]]:
    """The widget's query with the dashboard's filters and time range merged in.

    A dashboard filter on a dimension a widget's metrics cannot be split by (a state
    filter on a CAC widget) is skipped for that widget, with a note saying so.
    """
    query = widget.query
    notes: list[str] = []
    filters = list(query.filters)
    for flt in dashboard.filters:
        unsupported = [
            m
            for m in query.metrics
            if m in layer.model.metrics and flt.dimension not in layer.model.dimensions_for(m)
        ]
        if unsupported:
            notes.append(
                f"Not filtered by {flt.dimension}: {', '.join(unsupported)} is not broken "
                f"down by {flt.dimension}."
            )
            continue
        filters = [f for f in filters if f.dimension != flt.dimension] + [flt]
    time_range = query.time_range or dashboard.time_range
    return query.model_copy(update={"filters": filters, "time_range": time_range}), notes


def _shape_errors(widget: Widget) -> list[str]:
    q = widget.query
    errors: list[str] = []
    where = f"widget {widget.id!r} ({widget.type})"
    if widget.type == "kpi":
        if len(q.metrics) != 1:
            errors.append(f"{where}: a KPI shows exactly one metric.")
        if q.dimensions or q.grain:
            errors.append(f"{where}: a KPI has no dimensions and no grain.")
    elif widget.type == "line":
        if not q.grain:
            errors.append(f"{where}: a line chart needs a grain (day, week, month...).")
        if len(q.dimensions) > 1:
            errors.append(f"{where}: a line chart takes at most one dimension.")
        if q.dimensions and len(q.metrics) > 1:
            errors.append(f"{where}: with a dimension, a line chart shows one metric.")
        if len(q.metrics) > 3:
            errors.append(f"{where}: a line chart shows at most three metrics.")
    elif widget.type == "bar":
        if len(q.dimensions) != 1:
            errors.append(f"{where}: a bar chart needs exactly one dimension.")
        if q.grain:
            errors.append(f"{where}: a bar chart has no grain; use a line chart over time.")
        if len(q.metrics) > 2:
            errors.append(f"{where}: a bar chart shows at most two metrics.")
    return errors


def validate_spec(spec: Dashboard, layer: SemanticLayer, user: User) -> None:
    """Raise :class:`SpecError` listing every problem, or return quietly."""
    errors: list[str] = []
    ids = [w.id for w in spec.widgets]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        errors.append(f"Widget ids must be unique: {', '.join(dupes)}.")
    for widget in spec.widgets:
        shape = _shape_errors(widget)
        errors += shape
        if shape:
            continue
        query, _ = effective_query(widget, spec, layer)
        try:
            layer.compile(query, user)
        except AppError as exc:
            errors.append(f"widget {widget.id!r}: {exc}")
    for flt in spec.filters:
        if flt.dimension not in layer.model.dimensions:
            errors.append(f"Dashboard filter on unknown dimension {flt.dimension!r}.")
    if errors:
        raise SpecError("The dashboard is not valid:\n- " + "\n- ".join(errors))


def render(spec: Dashboard, layer: SemanticLayer, user: User) -> list[dict]:
    """Run every widget's query. A widget that fails shows its error instead of data."""
    out = []
    for widget in spec.widgets:
        query, notes = effective_query(widget, spec, layer)
        item = {"widget": widget.model_dump(mode="json"), "query": query.model_dump(mode="json")}
        try:
            result = layer.run(query, user).to_dict()
            result["notes"] = notes + result["notes"]
            item["data"] = result
        except AppError as exc:
            item["error"] = str(exc)
        out.append(item)
    return out


def describe_metric_formats(layer: SemanticLayer, spec: Dashboard) -> dict[str, dict]:
    """Label and format of every metric on the dashboard, so the client can format values."""
    names = {m for w in spec.widgets for m in w.query.metrics if m in layer.model.metrics}
    return {
        n: {"label": layer.model.metrics[n].label, "format": layer.model.metrics[n].format}
        for n in sorted(names)
    }
