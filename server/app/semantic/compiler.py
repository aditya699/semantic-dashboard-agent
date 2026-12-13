"""Validate a :class:`SemanticQuery` for one user and compile it to DuckDB SQL.

This is the only place SQL is written. Every identifier and expression comes from the
semantic model file; every value from the query is a bound parameter (``$p0``, ``$p1``...).

The statement is built in steps, one CTE each, so it reads top to bottom:

1. **One CTE per fact** (``sales``, ``marketing``): join only the dimension tables
   this query needs, filter (time range, the query's filters, and the user's row-level
   access), group by the period and dimensions, aggregate the base metrics.
2. **joined**: if the query needs two facts (CAC = marketing spend / new customers),
   full-outer-join their CTEs on the shared keys.
3. **metrics**: derived metrics from base metrics: ratios (AOV = net revenue / orders)
   and period-over-period growth (``LAG`` over the period).
4. **The final select**: columns, order, limit. In *compare mode* (``compare`` is set,
   or a growth metric has no grain) every row is tagged ``current`` or ``previous`` in
   step 1, and the final select puts the two side by side.

Row-level access is applied in step 1 from the user record, never from the query, so
no prompt can widen it: a filter that asks for rows outside it is refused, and a fact
that cannot be filtered by it (marketing spend has no region) is refused too.
"""

from __future__ import annotations

import calendar
import difflib
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.core.errors import AccessDeniedError, SemanticQueryError
from app.semantic.model import SemanticModel, User
from app.semantic.query import Filter, OrderBy, SemanticQuery

MAX_ROWS = 500


class UnknownMetricError(SemanticQueryError):
    """A metric the semantic layer does not define. ``suggestions`` are the closest ones."""

    def __init__(self, metric: str, suggestions: list[str], message: str) -> None:
        super().__init__(message)
        self.metric = metric
        self.suggestions = suggestions


@dataclass
class QueryContext:
    """Facts about the data the compiler needs: date bounds and valid dimension values."""

    min_date: date
    max_date: date
    allowed_values: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class CompiledQuery:
    sql: str
    params: dict[str, object]
    columns: list[str]
    query: SemanticQuery
    time_range: tuple[date, date]
    previous_range: tuple[date, date] | None
    notes: list[str]

    def display_sql(self) -> str:
        """The SQL with parameters written in, to copy into a DuckDB shell."""
        sql = self.sql
        for name in sorted(self.params, key=len, reverse=True):
            sql = sql.replace(f"${name}", _literal(self.params[name]))
        return sql


def _literal(value: object) -> str:
    if isinstance(value, date):
        return f"DATE '{value.isoformat()}'"
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return str(value)


class _Params:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}

    def add(self, value: object) -> str:
        name = f"p{len(self.values)}"
        self.values[name] = value
        return f"${name}"


# --- Dates -------------------------------------------------------------------------


def _add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year = day.year + month // 12
    month = month % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _month_end(day: date) -> date:
    return date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])


def _whole_months(start: date, end: date) -> int | None:
    """Number of whole calendar months in [start, end], or None if not month-aligned."""
    if start.day != 1 or end != _month_end(end):
        return None
    return (end.year - start.year) * 12 + end.month - start.month + 1


def resolve_time_range(query: SemanticQuery, ctx: QueryContext) -> tuple[date, date]:
    """Inclusive (start, end). Presets count back from the last day of data."""
    tr = query.time_range
    end = ctx.max_date
    if tr is None or (tr.preset is None and tr.start is None and tr.end is None):
        return ctx.min_date, end
    if tr.preset:
        month_start = date(end.year, end.month, 1)
        start = {
            "last_30_days": end - timedelta(days=29),
            "last_90_days": end - timedelta(days=89),
            "last_6_months": _add_months(month_start, -5),
            "last_12_months": _add_months(month_start, -11),
            "year_to_date": date(end.year, 1, 1),
            "all_time": ctx.min_date,
        }[tr.preset]
        return max(start, ctx.min_date), end
    start = tr.start or ctx.min_date
    end = tr.end or ctx.max_date
    if start > end:
        raise SemanticQueryError(f"The time range starts ({start}) after it ends ({end}).")
    return start, end


def previous_range(start: date, end: date, mode: str) -> tuple[date, date]:
    months = _whole_months(start, end)
    if mode == "previous_year":
        if months:
            return _add_months(start, -12), _month_end(_add_months(end, -12))
        return start - timedelta(days=364), end - timedelta(days=364)
    if months:
        return _add_months(start, -months), _month_end(_add_months(start, -1))
    length = (end - start).days + 1
    return start - timedelta(days=length), start - timedelta(days=1)


def _grain_start(day: date, grain: str) -> date:
    if grain == "day":
        return day
    if grain == "week":
        return day - timedelta(days=day.weekday())
    if grain == "month":
        return date(day.year, day.month, 1)
    if grain == "quarter":
        return date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
    return date(day.year, 1, 1)


def _grain_back(day: date, grain: str) -> date:
    """The start of the period before the one ``day`` starts."""
    if grain == "day":
        return day - timedelta(days=1)
    if grain == "week":
        return day - timedelta(days=7)
    return _add_months(day, {"month": -1, "quarter": -3, "year": -12}[grain])


# --- Validation ---------------------------------------------------------------------


def _closest(value: str, options: list[str]) -> str:
    match = difflib.get_close_matches(value, options, n=1, cutoff=0.5)
    return f" Did you mean {match[0]!r}?" if match else ""


def check_metric(model: SemanticModel, name: str) -> None:
    if name in model.metrics:
        return
    suggestions = model.closest_metrics(name)
    listed = ", ".join(f"{s} ({model.metrics[s].label})" for s in suggestions)
    raise UnknownMetricError(
        name,
        suggestions,
        f"{name!r} is not a metric in the semantic layer, so it cannot be shown "
        f"(nobody has defined how to calculate it). Closest defined metrics: {listed}. "
        "Ask the data team to add it to semantic_model.yaml if you need it.",
    )


def validate(
    model: SemanticModel, query: SemanticQuery, user: User, ctx: QueryContext
) -> tuple[list[str], list[Filter], list[Filter], list[str]]:
    """Check every name and value. Returns (facts, query filters, access filters, notes)."""
    notes: list[str] = []
    for name in query.metrics:
        check_metric(model, name)
    if len(set(query.metrics)) != len(query.metrics):
        raise SemanticQueryError("A metric is listed twice.")
    for name in query.dimensions:
        if name not in model.dimensions:
            raise SemanticQueryError(
                f"Unknown dimension {name!r}.{_closest(name, list(model.dimensions))} "
                f"Available: {', '.join(model.dimensions)}."
            )
    if len(set(query.dimensions)) != len(query.dimensions):
        raise SemanticQueryError("A dimension is listed twice.")

    needed = {f for m in query.metrics for f in model.facts_for(m)}
    facts = [f for f in model.facts if f in needed]  # YAML order: sales first
    used_dims = [*query.dimensions, *(f.dimension for f in query.filters)]
    for metric in query.metrics:
        allowed = model.dimensions_for(metric)
        for dim in used_dims:
            if dim not in model.dimensions:
                raise SemanticQueryError(
                    f"Unknown filter dimension {dim!r}.{_closest(dim, list(model.dimensions))}"
                )
            if dim not in allowed:
                raise SemanticQueryError(
                    f"{metric} cannot be broken down or filtered by {dim}. "
                    f"It is only available by: {', '.join(allowed) or 'time'}."
                )

    filters: list[Filter] = []
    for flt in query.filters:
        valid = ctx.allowed_values.get(flt.dimension)
        if valid is not None:
            for value in flt.values:
                if value not in valid:
                    raise SemanticQueryError(
                        f"{value!r} is not a {flt.dimension}.{_closest(value, valid)} "
                        f"Valid values: {', '.join(valid[:20])}."
                    )
        filters.append(flt)

    # Row-level access, from the user record only.
    access: list[Filter] = []
    for dim, allowed_values in user.access.items():
        for fact in facts:
            if fact not in model.dimensions[dim].sql:
                blocked = [m for m in query.metrics if fact in model.facts_for(m)]
                raise AccessDeniedError(
                    f"Access denied: {', '.join(blocked)} cannot be filtered by {dim}, and "
                    f"{user.name} may only see {dim} {', '.join(allowed_values)}. "
                    "It is not available to this user."
                )
        for flt in filters:
            if flt.dimension == dim and flt.op == "in":
                outside = [v for v in flt.values if v not in allowed_values]
                if outside:
                    raise AccessDeniedError(
                        f"Access denied: {user.name} may only see {dim} "
                        f"{', '.join(allowed_values)}, not {', '.join(outside)}."
                    )
        access.append(Filter(dimension=dim, op="in", values=list(allowed_values)))
        notes.append(f"Row-level access: only {dim} {', '.join(allowed_values)}.")

    if query.compare and query.grain:
        raise SemanticQueryError(
            "compare works on totals; with a grain, use a growth metric instead "
            "(e.g. revenue_growth_pct) or drop the grain."
        )
    order_fields = {"period", *query.dimensions, *query.metrics}
    for order in query.order_by:
        if order.field not in order_fields:
            raise SemanticQueryError(f"Cannot order by {order.field!r}: it is not in the query.")
    return facts, filters, access, notes


# --- Compilation --------------------------------------------------------------------


def _filter_sql(expr: str, flt: Filter, params: _Params) -> str:
    placeholders = ", ".join(params.add(v) for v in flt.values)
    if flt.op == "not_in":
        return f"({expr} IS NULL OR {expr} NOT IN ({placeholders}))"
    return f"{expr} IN ({placeholders})"


def compile_query(
    model: SemanticModel, query: SemanticQuery, user: User, ctx: QueryContext
) -> CompiledQuery:
    """Validate ``query`` for ``user`` and return parameterised SQL for it."""
    facts, filters, access, notes = validate(model, query, user, ctx)
    params = _Params()
    start, end = resolve_time_range(query, ctx)
    grain = query.grain
    dims = query.dimensions
    metrics = query.metrics
    has_growth = any(model.metrics[m].type == "growth" for m in metrics)

    compare_mode = query.compare or ("previous_period" if has_growth and not grain else None)
    prev: tuple[date, date] | None = None
    if compare_mode:
        prev = previous_range(start, end, compare_mode)
        notes.append(f"Compared {start} to {end} with {prev[0]} to {prev[1]}.")
        if prev[0] < ctx.min_date:
            notes.append(f"The comparison period starts before the data does ({ctx.min_date}).")
    if grain and _grain_start(start, grain) != start:
        notes.append(f"The first {grain} is partial: the range starts on {start}.")
    if grain and _grain_start(end + timedelta(days=1), grain) != end + timedelta(days=1):
        notes.append(f"The last {grain} is partial: the range ends on {end}.")
    scan_start = start
    if has_growth and grain:
        # Growth needs the period before the first one shown, so scan one grain earlier.
        scan_start = _grain_back(_grain_start(start, grain), grain)

    keys = (["bucket"] if compare_mode else []) + (["period"] if grain else []) + dims
    ctes: list[str] = []
    base_by_fact: dict[str, list[str]] = {f: [] for f in facts}
    for m in metrics:
        for base in model.base_metrics_for(m):
            fact = model.metrics[base].fact
            if base not in base_by_fact[fact]:  # type: ignore[index]
                base_by_fact[fact].append(base)  # type: ignore[index]

    for fname in facts:
        fact = model.facts[fname]
        t = fact.time_column
        select: list[str] = []
        where: list[str] = [fact.where] if fact.where else []
        if compare_mode and prev:
            cur_a, cur_b = params.add(start), params.add(end + timedelta(days=1))
            prev_a, prev_b = params.add(prev[0]), params.add(prev[1] + timedelta(days=1))
            select.append(
                f"CASE WHEN {t} >= {cur_a} AND {t} < {cur_b} THEN 'current' "
                f"ELSE 'previous' END AS bucket"
            )
            where.append(
                f"(({t} >= {cur_a} AND {t} < {cur_b}) OR ({t} >= {prev_a} AND {t} < {prev_b}))"
            )
        else:
            where.append(f"{t} >= {params.add(scan_start)}")
            where.append(f"{t} < {params.add(end + timedelta(days=1))}")
        if grain:
            select.append(f"CAST(date_trunc('{grain}', {t}) AS DATE) AS period")
        select += [f"{model.dimensions[d].sql[fname]} AS {d}" for d in dims]
        for base in base_by_fact[fname]:
            metric = model.metrics[base]
            if metric.type == "sum":
                select.append(f"SUM({metric.sql}) AS {base}")
            else:
                select.append(f"COUNT(DISTINCT {metric.sql}) AS {base}")
        for flt in filters:
            where.append(_filter_sql(model.dimensions[flt.dimension].sql[fname], flt, params))
        for flt in access:
            expr = model.dimensions[flt.dimension].sql[fname]
            where.append(f"{_filter_sql(expr, flt, params)}  -- row-level access ({user.id})")

        expressions = [t, *where, *select]
        joins = fact.joins_for(expressions)
        body = "  SELECT " + ",\n         ".join(select)
        body += f"\n  FROM {fact.table} {fact.alias}"
        for alias in joins:
            j = fact.joins[alias]
            body += f"\n  JOIN {j.table} {alias} ON {j.condition}"
        body += "\n  WHERE " + "\n    AND ".join(where)
        if keys:
            body += "\n  GROUP BY ALL"
        ctes.append(f"{fname} AS (\n{body}\n)")

    if len(facts) == 1:
        source = facts[0]
    else:
        a, b = facts
        cols = [f"COALESCE({a}.{k}, {b}.{k}) AS {k}" for k in keys]
        cols += [f"{f}.{m}" for f in facts for m in base_by_fact[f]]
        if keys:
            on = " AND ".join(f"{a}.{k} IS NOT DISTINCT FROM {b}.{k}" for k in keys)
            join = f"FULL OUTER JOIN {b} ON {on}"
        else:
            join = f"CROSS JOIN {b}"
        ctes.append(
            "joined AS (\n  SELECT " + ",\n         ".join(cols) + f"\n  FROM {a}\n  {join}\n)"
        )
        source = "joined"

    derived: list[str] = []
    partition = [k for k in keys if k not in ("period",)]
    for m in metrics:
        metric = model.metrics[m]
        if metric.type == "ratio":
            derived.append(f"{metric.numerator} / NULLIF({metric.denominator}, 0) AS {m}")
        elif metric.type == "growth" and grain:
            over = (
                f"PARTITION BY {', '.join(partition)} " if partition else ""
            ) + "ORDER BY period"
            lag = f"LAG({metric.of}) OVER ({over})"
            derived.append(f"{metric.of} / NULLIF({lag}, 0) - 1 AS {m}")
    if derived:
        ctes.append(
            "metrics AS (\n  SELECT *,\n         "
            + ",\n         ".join(derived)
            + f"\n  FROM {source}\n)"
        )
        source = "metrics"

    columns = (["period"] if grain else []) + dims
    if compare_mode:
        out = list(dims)
        for m in metrics:
            metric = model.metrics[m]
            if metric.type == "growth":
                out.append(
                    f"MAX(CASE WHEN bucket = 'current' THEN {metric.of} END) / "
                    f"NULLIF(MAX(CASE WHEN bucket = 'previous' THEN {metric.of} END), 0) - 1 AS {m}"
                )
            else:
                out.append(f"MAX(CASE WHEN bucket = 'current' THEN {m} END) AS {m}")
        if query.compare:
            for m in metrics:
                if model.metrics[m].type != "growth":
                    out.append(f"MAX(CASE WHEN bucket = 'previous' THEN {m} END) AS {m}__previous")
        final = "SELECT " + ",\n       ".join(out) + f"\nFROM {source}"
        if dims:
            final += "\nGROUP BY ALL"
        columns += metrics
        if query.compare:
            columns += [f"{m}__previous" for m in metrics if model.metrics[m].type != "growth"]
    else:
        final = "SELECT " + ", ".join(columns + metrics) + f"\nFROM {source}"
        if scan_start != start:
            final += f"\nWHERE period >= {params.add(_grain_start(start, grain))}"  # type: ignore[arg-type]
        columns += metrics

    order: list[OrderBy] = list(query.order_by)
    if not order:
        order = [OrderBy(field="period", direction="asc")] if grain else []
        if not grain and (dims or compare_mode):
            order = [OrderBy(field=metrics[0], direction="desc")]
    order_sql = [f"{o.field} {o.direction.upper()} NULLS LAST" for o in order]
    order_sql += [f"{d} ASC" for d in dims if d not in {o.field for o in order}]
    if order_sql:
        final += "\nORDER BY " + ", ".join(order_sql)
    limit = min(query.limit or MAX_ROWS, MAX_ROWS)
    final += f"\nLIMIT {int(limit)}"

    sql = "WITH " + ",\n".join(ctes) + "\n" + final
    return CompiledQuery(
        sql=sql,
        params=params.values,
        columns=columns,
        query=query,
        time_range=(start, end),
        previous_range=prev,
        notes=notes,
    )
