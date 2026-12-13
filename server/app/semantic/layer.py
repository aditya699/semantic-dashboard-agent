"""The semantic layer as a service: the model, the users, and the warehouse behind them.

``SemanticLayer.run(query, user)`` is the one door to the data. The agent's tools, the
dashboard renderer, the MCP server and the API all go through it.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from pathlib import Path

import duckdb

from app.core.errors import SemanticQueryError, WarehouseMissingError
from app.semantic.compiler import CompiledQuery, QueryContext, compile_query
from app.semantic.model import SemanticModel, User, load_semantic_model, load_users
from app.semantic.query import SemanticQuery

logger = logging.getLogger(__name__)


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[dict]
    compiled: CompiledQuery
    ms: float

    def to_dict(self) -> dict:
        start, end = self.compiled.time_range
        prev = self.compiled.previous_range
        return {
            "columns": self.columns,
            "rows": self.rows,
            "row_count": len(self.rows),
            "time_range": {"start": start.isoformat(), "end": end.isoformat()},
            "previous_range": (
                {"start": prev[0].isoformat(), "end": prev[1].isoformat()} if prev else None
            ),
            "notes": self.compiled.notes,
            "sql": self.compiled.display_sql(),
            "ms": self.ms,
        }


def _jsonable(value: object) -> object:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return round(value, 6)
    return value


class SemanticLayer:
    def __init__(self, model: SemanticModel, users: dict[str, User], warehouse: Path) -> None:
        self.model = model
        self.users = users
        self.warehouse = warehouse

    @classmethod
    def from_files(cls, model_path: Path, users_path: Path, warehouse: Path) -> SemanticLayer:
        model = load_semantic_model(model_path)
        return cls(model, load_users(users_path, model), warehouse)

    def connect(self) -> duckdb.DuckDBPyConnection:
        if not self.warehouse.exists():
            raise WarehouseMissingError(
                f"No warehouse at {self.warehouse}. Run `python -m app.cli generate`."
            )
        return duckdb.connect(str(self.warehouse), read_only=True)

    def user(self, user_id: str) -> User:
        try:
            return self.users[user_id]
        except KeyError:
            raise SemanticQueryError(f"Unknown user {user_id!r}.") from None

    @cached_property
    def context(self) -> QueryContext:
        """Date bounds and every dimension's values, read once from the warehouse."""
        con = self.connect()
        try:
            lo, hi = con.execute("SELECT MIN(date_day), MAX(date_day) FROM dim_date").fetchone()
            values: dict[str, list[str]] = {}
            for name, dim in self.model.dimensions.items():
                fname, expr = next(iter(dim.sql.items()))
                fact = self.model.facts[fname]
                joins = "".join(
                    f" JOIN {fact.joins[a].table} {a} ON {fact.joins[a].condition}"
                    for a in fact.joins_for([expr])
                )
                rows = con.execute(
                    f"SELECT DISTINCT {expr} AS v FROM {fact.table} {fact.alias}{joins} "
                    "WHERE v IS NOT NULL ORDER BY v"
                ).fetchall()
                values[name] = [str(r[0]) for r in rows]
        finally:
            con.close()
        return QueryContext(min_date=lo, max_date=hi, allowed_values=values)

    def compile(self, query: SemanticQuery, user: User) -> CompiledQuery:
        return compile_query(self.model, query, user, self.context)

    def run(self, query: SemanticQuery, user: User) -> QueryResult:
        compiled = self.compile(query, user)
        t0 = time.perf_counter()
        con = self.connect()
        try:
            cursor = con.execute(compiled.sql, compiled.params)
            names = [d[0] for d in cursor.description]
            rows = [
                {k: _jsonable(v) for k, v in zip(names, row, strict=True)}
                for row in cursor.fetchall()
            ]
        finally:
            con.close()
        ms = round((time.perf_counter() - t0) * 1000, 1)
        logger.debug("query for %s: %s rows in %s ms", user.id, len(rows), ms)
        return QueryResult(columns=compiled.columns, rows=rows, compiled=compiled, ms=ms)

    def dimension_values(self, dimension: str, user: User) -> list[str]:
        if dimension not in self.model.dimensions:
            raise SemanticQueryError(
                f"Unknown dimension {dimension!r}. Available: {', '.join(self.model.dimensions)}."
            )
        values = self.context.allowed_values.get(dimension, [])
        if dimension in user.access:
            values = [v for v in values if v in user.access[dimension]]
        elif user.access:
            # e.g. a West-only user asking for cities: only the cities they can see.
            q = SemanticQuery(metrics=["orders"], dimensions=[dimension], limit=500)
            values = sorted(str(r[dimension]) for r in self.run(q, user).rows)
        return values
