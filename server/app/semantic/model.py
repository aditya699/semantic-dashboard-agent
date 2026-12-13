"""The semantic model (``semantic_model.yaml``) and the users file (``users.yaml``).

Loading validates the files themselves: every metric's fact exists, every derived
metric points at metrics that exist, every expression only uses aliases its fact
declares. A typo in the YAML fails at startup, not in the middle of someone's dashboard.

Expressions in the YAML (``sql:``, ``on:``, ``where:``) are trusted: they are written by
the data team and reviewed like code. Values from a query are never put into SQL text;
they are bound parameters (see ``compiler.py``).
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")
ALIAS_REF = re.compile(r"\b([a-z_][a-z0-9_]*)\.[a-z_]")

MetricType = Literal["sum", "count_distinct", "ratio", "growth"]
Format = Literal["inr", "number", "percent"]
BASE_TYPES = {"sum", "count_distinct"}


def aliases_in(expression: str) -> set[str]:
    """Table aliases an expression refers to: ``cust.region`` -> ``{"cust"}``."""
    return set(ALIAS_REF.findall(expression))


class Join(BaseModel):
    table: str
    condition: str


class Fact(BaseModel):
    description: str = ""
    table: str
    alias: str
    time_column: str
    where: str | None = None
    joins: dict[str, Join] = Field(default_factory=dict)

    def joins_for(self, expressions: list[str]) -> list[str]:
        """The joins needed for ``expressions``, in an order where each join's ``on``
        condition only refers to tables already joined."""
        needed: set[str] = set()
        todo = [a for e in expressions for a in aliases_in(e)]
        while todo:
            alias = todo.pop()
            if alias == self.alias or alias in needed:
                continue
            needed.add(alias)
            todo.extend(aliases_in(self.joins[alias].condition))
        # The YAML lists joins in a valid order; keep it.
        return [a for a in self.joins if a in needed]


class Dimension(BaseModel):
    label: str
    description: str = ""
    sql: dict[str, str]  # fact name -> expression

    def facts(self) -> list[str]:
        return list(self.sql)


class Metric(BaseModel):
    label: str
    description: str = ""
    format: Format = "number"
    type: MetricType
    synonyms: list[str] = Field(default_factory=list)
    # base metrics
    fact: str | None = None
    sql: str | None = None
    # ratio
    numerator: str | None = None
    denominator: str | None = None
    # growth
    of: str | None = None

    @property
    def is_base(self) -> bool:
        return self.type in BASE_TYPES


class SemanticModel(BaseModel):
    facts: dict[str, Fact]
    dimensions: dict[str, Dimension]
    metrics: dict[str, Metric]

    @model_validator(mode="after")
    def _check(self) -> SemanticModel:
        for name in [*self.facts, *self.dimensions, *self.metrics]:
            if not IDENTIFIER.match(name):
                raise ValueError(f"{name!r} is not a plain identifier")
        for fname, fact in self.facts.items():
            known = {fact.alias, *fact.joins}
            for expr in [
                fact.time_column,
                fact.where or "",
                *(j.condition for j in fact.joins.values()),
            ]:
                if unknown := aliases_in(expr) - known:
                    raise ValueError(f"fact {fname}: unknown alias {unknown} in {expr!r}")
        for dname, dim in self.dimensions.items():
            for fname, expr in dim.sql.items():
                fact = self.facts.get(fname)
                if fact is None:
                    raise ValueError(f"dimension {dname}: unknown fact {fname!r}")
                if unknown := aliases_in(expr) - {fact.alias, *fact.joins}:
                    raise ValueError(f"dimension {dname}: unknown alias {unknown}")
        for mname, metric in self.metrics.items():
            if metric.is_base:
                fact = self.facts.get(metric.fact or "")
                if fact is None or not metric.sql:
                    raise ValueError(f"metric {mname}: a base metric needs a fact and sql")
                if unknown := aliases_in(metric.sql) - {fact.alias, *fact.joins}:
                    raise ValueError(f"metric {mname}: unknown alias {unknown}")
            elif metric.type == "ratio":
                for part in (metric.numerator, metric.denominator):
                    if part not in self.metrics or not self.metrics[part].is_base:
                        raise ValueError(f"metric {mname}: {part!r} is not a base metric")
            elif metric.type == "growth" and (
                metric.of not in self.metrics or not self.metrics[metric.of].is_base
            ):
                raise ValueError(f"metric {mname}: 'of' must name a base metric")
        return self

    # --- Helpers -------------------------------------------------------------------

    def base_metrics_for(self, name: str) -> list[str]:
        """The base metrics a metric is computed from (itself, if it is one)."""
        metric = self.metrics[name]
        if metric.is_base:
            return [name]
        if metric.type == "ratio":
            return [metric.numerator, metric.denominator]  # type: ignore[list-item]
        return [metric.of]  # type: ignore[list-item]

    def facts_for(self, name: str) -> set[str]:
        return {self.metrics[b].fact for b in self.base_metrics_for(name)}  # type: ignore[misc]

    def dimensions_for(self, name: str) -> list[str]:
        """Dimensions every fact behind ``name`` can be broken down by."""
        facts = self.facts_for(name)
        return [d for d, dim in self.dimensions.items() if facts <= set(dim.sql)]

    def closest_metrics(self, asked: str, n: int = 3) -> list[str]:
        """Defined metrics closest to a name that is not defined, best first."""
        words = asked.lower().replace("_", " ").replace("-", " ").strip()
        scores: dict[str, float] = {}
        for name, metric in self.metrics.items():
            candidates = [name.replace("_", " "), metric.label.lower(), *metric.synonyms]
            best = 0.0
            for cand in candidates:
                score = difflib.SequenceMatcher(None, words, cand.lower()).ratio()
                # Sharing a whole word ("profit margin" vs "margin") counts for a lot.
                if set(words.split()) & set(cand.lower().split()):
                    score += 0.35
                best = max(best, score)
            scores[name] = best
        return sorted(scores, key=lambda k: -scores[k])[:n]

    def catalog(self) -> dict:
        """A compact description of everything queryable, for tools and the UI."""
        return {
            "metrics": [
                {
                    "name": name,
                    "label": m.label,
                    "format": m.format,
                    "description": m.description,
                    "dimensions": self.dimensions_for(name),
                }
                for name, m in self.metrics.items()
            ],
            "dimensions": [
                {"name": name, "label": d.label, "description": d.description}
                for name, d in self.dimensions.items()
            ],
            "grains": ["day", "week", "month", "quarter", "year"],
            "time_ranges": list(TIME_RANGE_PRESETS),
        }


TIME_RANGE_PRESETS = [
    "last_30_days",
    "last_90_days",
    "last_6_months",
    "last_12_months",
    "year_to_date",
    "all_time",
]


class User(BaseModel):
    id: str = ""
    name: str
    role: str
    focus: str = ""
    first_request: str = ""
    access: dict[str, list[str]] = Field(default_factory=dict)

    def access_summary(self) -> str:
        if not self.access:
            return "all rows"
        return "; ".join(f"{dim} in {', '.join(values)}" for dim, values in self.access.items())


def load_semantic_model(path: Path) -> SemanticModel:
    return SemanticModel.model_validate(yaml.safe_load(path.read_text("utf-8")))


def load_users(path: Path, model: SemanticModel | None = None) -> dict[str, User]:
    raw = yaml.safe_load(path.read_text("utf-8"))["users"]
    users = {uid: User.model_validate({**data, "id": uid}) for uid, data in raw.items()}
    if model is not None:
        for user in users.values():
            for dim in user.access:
                if dim not in model.dimensions:
                    raise ValueError(f"user {user.id}: access on unknown dimension {dim!r}")
    return users
