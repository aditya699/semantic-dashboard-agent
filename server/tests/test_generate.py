import duckdb

from app.warehouse.generate import WINDOW_END, WINDOW_START, build_warehouse


def test_tables_and_window(warehouse):
    con = duckdb.connect(str(warehouse), read_only=True)
    lo, hi = con.execute("SELECT MIN(order_date), MAX(order_date) FROM fact_orders").fetchone()
    assert lo >= WINDOW_START and hi <= WINDOW_END
    for table in ("dim_customer", "fact_orders", "fact_order_lines", "fact_marketing_spend"):
        assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] > 0


def test_one_first_order_per_customer_and_lines_add_up(warehouse):
    con = duckdb.connect(str(warehouse), read_only=True)
    worst = con.execute(
        "SELECT MAX(n) FROM (SELECT COUNT(*) n FROM fact_orders "
        "WHERE is_first_order GROUP BY customer_id)"
    ).fetchone()[0]
    assert worst == 1
    off = con.execute(
        "SELECT COUNT(*) FROM fact_order_lines "
        "WHERE abs(gross_amount - discount_amount - net_amount) > 0.011"
    ).fetchone()[0]
    assert off == 0
    # A first order is never returned, and it is on the customer's first-order date.
    bad = con.execute(
        """SELECT COUNT(*) FROM fact_orders o JOIN dim_customer c USING (customer_id)
           WHERE o.is_first_order
             AND (o.status <> 'delivered' OR o.order_date <> c.first_order_date)"""
    ).fetchone()[0]
    assert bad == 0


def test_same_seed_same_warehouse(tmp_path):
    a, b = tmp_path / "a.duckdb", tmp_path / "b.duckdb"
    sa = build_warehouse(a, customers=1500, seed=3)
    sb = build_warehouse(b, customers=1500, seed=3)
    assert sa.tables == sb.tables
    totals = [
        duckdb.connect(str(p), read_only=True)
        .execute("SELECT SUM(net_amount) FROM fact_order_lines")
        .fetchone()[0]
        for p in (a, b)
    ]
    assert totals[0] == totals[1]
