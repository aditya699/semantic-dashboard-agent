from datetime import date

import pytest

from app.core.errors import AccessDeniedError, SemanticQueryError
from app.semantic.compiler import UnknownMetricError, previous_range
from app.semantic.query import SemanticQuery


def q(**kw) -> SemanticQuery:
    return SemanticQuery.model_validate(kw)


def test_total_matches_raw_sql(layer):
    rows = layer.run(q(metrics=["net_revenue", "orders"]), layer.user("riya")).rows
    con = layer.connect()
    want = con.execute(
        """SELECT SUM(l.net_amount), COUNT(DISTINCT o.order_id) FROM fact_order_lines l
           JOIN fact_orders o USING (order_id) WHERE o.status = 'delivered'"""
    ).fetchone()
    assert rows[0]["net_revenue"] == pytest.approx(want[0])
    assert rows[0]["orders"] == want[1]


def test_unknown_metric_lists_closest(layer):
    with pytest.raises(UnknownMetricError) as exc:
        layer.compile(q(metrics=["gmv"]), layer.user("riya"))
    assert exc.value.suggestions[0] == "net_revenue"
    assert "Closest defined metrics" in str(exc.value)


def test_unknown_value_suggests_spelling(layer):
    with pytest.raises(SemanticQueryError, match="Did you mean 'Maharashtra'"):
        layer.compile(
            q(metrics=["orders"], filters=[{"dimension": "state", "values": ["Maharastra"]}]),
            layer.user("riya"),
        )


def test_values_are_parameters_never_sql_text(layer):
    evil = "West' OR 1=1 --"
    with pytest.raises(SemanticQueryError):
        layer.compile(
            q(metrics=["orders"], filters=[{"dimension": "region", "values": [evil]}]),
            layer.user("riya"),
        )
    compiled = layer.compile(
        q(metrics=["orders"], filters=[{"dimension": "region", "values": ["West"]}]),
        layer.user("riya"),
    )
    assert "'West'" not in compiled.sql and "West" in compiled.params.values()


def test_query_has_no_sql_or_user_field():
    with pytest.raises(ValueError):
        q(metrics=["orders"], sql="SELECT 1")
    with pytest.raises(ValueError):
        q(metrics=["orders"], user="vikram")


def test_row_level_access_is_added_for_restricted_user(layer):
    compiled = layer.compile(q(metrics=["orders"]), layer.user("anjali"))
    assert "row-level access (anjali)" in compiled.sql
    rows = layer.run(q(metrics=["orders"], dimensions=["region"]), layer.user("anjali")).rows
    assert [r["region"] for r in rows] == ["West"]


def test_row_level_access_cannot_be_widened(layer):
    anjali = layer.user("anjali")
    for values in (["North"], ["West", "South"]):
        with pytest.raises(AccessDeniedError):
            layer.run(
                q(metrics=["orders"], filters=[{"dimension": "region", "values": values}]), anjali
            )
    with pytest.raises(AccessDeniedError, match="cannot be filtered by region"):
        layer.run(q(metrics=["marketing_spend"]), anjali)


def test_metric_only_breaks_down_by_its_facts_dimensions(layer):
    with pytest.raises(SemanticQueryError, match="only available by: channel, channel_type"):
        layer.compile(q(metrics=["cac"], dimensions=["segment"]), layer.user("riya"))


def test_cross_fact_ratio_joins_two_facts(layer):
    compiled = layer.compile(q(metrics=["cac"], dimensions=["channel"]), layer.user("riya"))
    assert "FULL OUTER JOIN" in compiled.sql
    rows = layer.run(
        q(metrics=["cac", "marketing_spend", "new_customers"], dimensions=["channel"]),
        layer.user("riya"),
    ).rows
    for r in rows:
        assert r["cac"] == pytest.approx(r["marketing_spend"] / r["new_customers"])


def test_only_needed_joins(layer):
    sql = layer.compile(q(metrics=["net_revenue"]), layer.user("riya")).sql
    assert "dim_customer" not in sql and "dim_product" not in sql
    sql = layer.compile(q(metrics=["net_revenue"], dimensions=["channel"]), layer.user("riya")).sql
    assert "dim_customer" in sql and "dim_channel" in sql  # channel is reached through customer


def test_presets_and_previous_ranges(layer):
    c = layer.compile(
        q(metrics=["orders"], time_range={"preset": "last_12_months"}, compare="previous_period"),
        layer.user("riya"),
    )
    assert c.time_range == (date(2025, 12, 1), date(2026, 11, 30))
    assert c.previous_range == (date(2024, 12, 1), date(2025, 11, 30))
    assert previous_range(date(2026, 9, 2), date(2026, 11, 30), "previous_period") == (
        date(2026, 6, 4),
        date(2026, 9, 1),
    )
    assert previous_range(date(2026, 6, 1), date(2026, 11, 30), "previous_year") == (
        date(2025, 6, 1),
        date(2025, 11, 30),
    )


def test_compare_returns_previous_columns(layer):
    rows = layer.run(
        q(
            metrics=["net_revenue", "aov"],
            time_range={"preset": "last_6_months"},
            compare="previous_period",
        ),
        layer.user("riya"),
    ).rows
    assert set(rows[0]) == {"net_revenue", "aov", "net_revenue__previous", "aov__previous"}


def test_growth_with_grain_has_no_gap_in_first_period(layer):
    rows = layer.run(
        q(
            metrics=["revenue_growth_pct", "net_revenue"],
            grain="month",
            time_range={"preset": "last_6_months"},
        ),
        layer.user("riya"),
    ).rows
    assert rows[0]["period"] == "2026-06-01"
    assert rows[0]["revenue_growth_pct"] is not None  # May was scanned to compute June's growth
    assert len(rows) == 6


def test_compare_with_grain_is_refused(layer):
    with pytest.raises(SemanticQueryError, match="compare works on totals"):
        layer.compile(
            q(metrics=["orders"], grain="month", compare="previous_period"), layer.user("riya")
        )


def test_dimension_values_respect_access(layer):
    assert layer.dimension_values("region", layer.user("anjali")) == ["West"]
    assert set(layer.dimension_values("state", layer.user("anjali"))) <= {"Maharashtra", "Gujarat"}
    assert len(layer.dimension_values("region", layer.user("riya"))) == 4
