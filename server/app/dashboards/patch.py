"""Small, named edits to a dashboard: how follow-ups like "make it weekly" are applied.

The agent could resend the whole spec for every change, but a list of operations is
easier to check, cheaper, and shows the user exactly what changed. ``apply_patch`` is
all-or-nothing: if any operation fails, the dashboard is left as it was.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.core.errors import SpecError
from app.dashboards.spec import Dashboard, Widget, WidgetType
from app.semantic.query import Filter, Grain, SemanticQuery, TimeRange


class Op(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SetTitle(Op):
    op: Literal["set_title"]
    title: str = Field(min_length=1, max_length=80)


class AddWidget(Op):
    op: Literal["add_widget"]
    widget: Widget
    position: int | None = Field(default=None, description="Index to insert at; default: end.")


class RemoveWidget(Op):
    op: Literal["remove_widget"]
    id: str


class UpdateWidget(Op):
    op: Literal["update_widget"]
    id: str
    title: str | None = None
    type: WidgetType | None = None
    query: SemanticQuery | None = Field(default=None, description="Replaces the whole query.")
    note: str | None = None


class MoveWidget(Op):
    op: Literal["move_widget"]
    id: str
    position: int


class SetFilter(Op):
    op: Literal["set_filter"]
    filter: Filter = Field(description="Replaces any dashboard filter on the same dimension.")


class RemoveFilter(Op):
    op: Literal["remove_filter"]
    dimension: str


class SetGrain(Op):
    op: Literal["set_grain"]
    grain: Grain
    widget_ids: list[str] | None = Field(
        default=None, description="Default: every widget that already has a grain."
    )


class SetTimeRange(Op):
    op: Literal["set_time_range"]
    time_range: TimeRange = Field(
        description="Becomes the dashboard default; widget-level ranges are cleared."
    )


PatchOp = Annotated[
    SetTitle
    | AddWidget
    | RemoveWidget
    | UpdateWidget
    | MoveWidget
    | SetFilter
    | RemoveFilter
    | SetGrain
    | SetTimeRange,
    Field(discriminator="op"),
]
PATCH_OPS = TypeAdapter(list[PatchOp])
ADVERB = {
    "day": "daily",
    "week": "weekly",
    "month": "monthly",
    "quarter": "quarterly",
    "year": "yearly",
}


def _index(spec: Dashboard, widget_id: str) -> int:
    for i, w in enumerate(spec.widgets):
        if w.id == widget_id:
            return i
    ids = ", ".join(w.id for w in spec.widgets)
    raise SpecError(f"No widget {widget_id!r} on this dashboard. Widgets: {ids}.")


def apply_patch(spec: Dashboard, ops: list[PatchOp]) -> tuple[Dashboard, list[str]]:
    """Return the patched copy and a plain-English line per change. Does not validate
    against the semantic layer; the caller runs ``validate_spec`` on the result."""
    new = spec.model_copy(deep=True)
    changes: list[str] = []
    for op in ops:
        if isinstance(op, SetTitle):
            new.title = op.title
            changes.append(f"Renamed the dashboard to {op.title!r}.")
        elif isinstance(op, AddWidget):
            pos = len(new.widgets) if op.position is None else op.position
            new.widgets.insert(pos, op.widget)
            changes.append(f"Added {op.widget.type} {op.widget.title!r}.")
        elif isinstance(op, RemoveWidget):
            removed = new.widgets.pop(_index(new, op.id))
            changes.append(f"Removed {removed.type} {removed.title!r}.")
        elif isinstance(op, UpdateWidget):
            i = _index(new, op.id)
            fields = {k: v for k, v in op.model_dump(exclude={"op", "id"}).items() if v is not None}
            new.widgets[i] = Widget.model_validate({**new.widgets[i].model_dump(), **fields})
            changes.append(f"Updated {new.widgets[i].title!r} ({', '.join(fields)}).")
        elif isinstance(op, MoveWidget):
            widget = new.widgets.pop(_index(new, op.id))
            new.widgets.insert(op.position, widget)
            changes.append(f"Moved {widget.title!r} to position {op.position}.")
        elif isinstance(op, SetFilter):
            new.filters = [f for f in new.filters if f.dimension != op.filter.dimension]
            new.filters.append(op.filter)
            verb = "Excluding" if op.filter.op == "not_in" else "Only"
            changes.append(f"{verb} {op.filter.dimension} {', '.join(op.filter.values)}.")
        elif isinstance(op, RemoveFilter):
            before = len(new.filters)
            new.filters = [f for f in new.filters if f.dimension != op.dimension]
            if len(new.filters) == before:
                raise SpecError(f"There is no dashboard filter on {op.dimension!r}.")
            changes.append(f"Removed the {op.dimension} filter.")
        elif isinstance(op, SetGrain):
            targets = op.widget_ids or [w.id for w in new.widgets if w.query.grain]
            if not targets:
                raise SpecError("No widget on this dashboard is over time, so there is no grain.")
            for wid in targets:
                i = _index(new, wid)
                query = new.widgets[i].query.model_copy(update={"grain": op.grain})
                new.widgets[i] = new.widgets[i].model_copy(update={"query": query})
            changes.append(f"Set {len(targets)} widget(s) to {ADVERB[op.grain]}.")
        elif isinstance(op, SetTimeRange):
            new.time_range = op.time_range
            for i, w in enumerate(new.widgets):
                if w.query.time_range is not None:
                    query = w.query.model_copy(update={"time_range": None})
                    new.widgets[i] = w.model_copy(update={"query": query})
            label = op.time_range.preset or f"{op.time_range.start} to {op.time_range.end}"
            changes.append(f"Time range set to {label}.")
    return new, changes
