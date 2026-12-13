import pytest

from app.core.errors import SpecError
from app.dashboards.patch import PATCH_OPS, apply_patch
from app.dashboards.spec import Dashboard, effective_query, render, validate_spec

SPEC = {
    "title": "Test",
    "time_range": {"preset": "last_12_months"},
    "widgets": [
        {
            "id": "rev",
            "type": "kpi",
            "title": "Revenue",
            "query": {"metrics": ["net_revenue"], "compare": "previous_period"},
        },
        {
            "id": "trend",
            "type": "line",
            "title": "Trend",
            "query": {"metrics": ["orders"], "grain": "month"},
        },
        {
            "id": "cac",
            "type": "bar",
            "title": "CAC",
            "query": {"metrics": ["cac"], "dimensions": ["channel"]},
        },
        {
            "id": "tbl",
            "type": "table",
            "title": "Table",
            "query": {"metrics": ["orders"], "dimensions": ["segment"]},
        },
    ],
}


def spec(**changes) -> Dashboard:
    return Dashboard.model_validate({**SPEC, **changes})


def patch(d: Dashboard, ops: list[dict]) -> Dashboard:
    return apply_patch(d, PATCH_OPS.validate_python(ops))[0]


def test_valid_spec_renders(layer):
    d = spec()
    validate_spec(d, layer, layer.user("riya"))
    items = render(d, layer, layer.user("riya"))
    assert all("data" in i for i in items)
    assert items[0]["data"]["rows"][0]["net_revenue__previous"] is not None


@pytest.mark.parametrize(
    "widget, message",
    [
        ({"type": "kpi", "query": {"metrics": ["orders", "aov"]}}, "exactly one metric"),
        (
            {
                "type": "line",
                "query": {
                    "metrics": ["orders"],
                    "dimensions": ["segment", "region"],
                    "grain": "month",
                },
            },
            "at most one dimension",
        ),
        (
            {
                "type": "bar",
                "query": {"metrics": ["orders"], "grain": "week", "dimensions": ["segment"]},
            },
            "no grain",
        ),
        ({"type": "table", "query": {"metrics": ["profit"]}}, "not a metric"),
    ],
)
def test_invalid_widgets_are_rejected(layer, widget, message):
    d = Dashboard.model_validate({"title": "x", "widgets": [{"id": "w", "title": "w", **widget}]})
    with pytest.raises(SpecError, match=message):
        validate_spec(d, layer, layer.user("riya"))


def test_restricted_user_cannot_save_a_widget_outside_access(layer):
    d = spec()  # has a CAC widget: marketing spend cannot be limited to a region
    with pytest.raises(SpecError, match="Access denied"):
        validate_spec(d, layer, layer.user("anjali"))


def test_patch_ops():
    d = spec()
    d = patch(d, [{"op": "set_grain", "grain": "week"}])
    assert d.widgets[1].query.grain == "week" and d.widgets[0].query.grain is None
    d = patch(d, [{"op": "remove_widget", "id": "tbl"}, {"op": "set_title", "title": "Mine"}])
    assert [w.id for w in d.widgets] == ["rev", "trend", "cac"] and d.title == "Mine"
    d = patch(
        d,
        [
            {
                "op": "add_widget",
                "position": 0,
                "widget": {
                    "id": "rr",
                    "type": "kpi",
                    "title": "Repeat",
                    "query": {"metrics": ["repeat_rate"]},
                },
            }
        ],
    )
    assert d.widgets[0].id == "rr"
    d = patch(
        d, [{"op": "set_filter", "filter": {"dimension": "state", "values": ["Maharashtra"]}}]
    )
    d = patch(d, [{"op": "set_filter", "filter": {"dimension": "state", "values": ["Gujarat"]}}])
    assert [f.values for f in d.filters] == [["Gujarat"]]
    d = patch(d, [{"op": "update_widget", "id": "trend", "type": "table"}])
    assert d.widgets[2].type == "table"


def test_patch_is_all_or_nothing():
    d = spec()
    with pytest.raises(SpecError, match="No widget 'nope'"):
        patch(d, [{"op": "set_title", "title": "New"}, {"op": "remove_widget", "id": "nope"}])
    assert d.title == "Test"


def test_dashboard_filter_skips_widgets_that_cannot_take_it(layer):
    d = patch(
        spec(), [{"op": "set_filter", "filter": {"dimension": "state", "values": ["Maharashtra"]}}]
    )
    q, notes = effective_query(d.widgets[2], d, layer)  # CAC
    assert q.filters == [] and "Not filtered by state" in notes[0]
    q, notes = effective_query(d.widgets[1], d, layer)
    assert q.filters[0].values == ["Maharashtra"] and notes == []
    assert q.time_range.preset == "last_12_months"  # dashboard default


def test_store_keeps_versions_and_undoes(store):
    a, b = spec(), spec(title="Second")
    store.save("riya", a, "first", [])
    store.save("riya", b, "second", [])
    assert store.load("riya").dashboard.title == "Second"
    assert store.undo("riya").dashboard.title == "Test"
    assert store.undo("riya") is None
