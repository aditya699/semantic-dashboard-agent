"""The semantic query: what the agent sends and what every dashboard widget is bound to.

It names metrics and dimensions from the semantic model and filters on dimension values.
It has no field that could carry SQL, and no field that says who is asking: the user
comes from the session, so a prompt cannot change it.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Grain = Literal["day", "week", "month", "quarter", "year"]
Preset = Literal[
    "last_30_days", "last_90_days", "last_6_months", "last_12_months", "year_to_date", "all_time"
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Filter(Strict):
    dimension: str = Field(description="A dimension name from the semantic model.")
    op: Literal["in", "not_in"] = Field(
        default="in", description="in: keep these values; not_in: drop these values."
    )
    values: list[str] = Field(min_length=1, description="Dimension values, e.g. ['Maharashtra'].")


class TimeRange(Strict):
    preset: Preset | None = Field(
        default=None, description="A relative range, counted back from the last day of data."
    )
    start: date | None = Field(default=None, description="First day included (YYYY-MM-DD).")
    end: date | None = Field(default=None, description="Last day included (YYYY-MM-DD).")


class OrderBy(Strict):
    field: str = Field(description="A metric or dimension in the query, or 'period'.")
    direction: Literal["asc", "desc"] = "desc"


class SemanticQuery(Strict):
    metrics: list[str] = Field(min_length=1, description="Metric names from the semantic model.")
    dimensions: list[str] = Field(default_factory=list, description="Dimensions to group by.")
    filters: list[Filter] = Field(default_factory=list)
    grain: Grain | None = Field(
        default=None, description="Group by time at this grain (adds a 'period' column)."
    )
    time_range: TimeRange | None = Field(
        default=None, description="Which days to include. Default: all time."
    )
    compare: Literal["previous_period", "previous_year"] | None = Field(
        default=None,
        description="Also return each metric for the comparison range, as '<metric>__previous'. "
        "Only without a grain.",
    )
    order_by: list[OrderBy] = Field(default_factory=list)
    limit: int | None = Field(default=None, ge=1, le=500)
