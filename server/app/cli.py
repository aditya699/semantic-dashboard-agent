"""Command line: build the warehouse, seed the dashboards, talk to the agent, evaluate.

uv run python -m app.cli generate                       # the DuckDB warehouse (seconds)
uv run python -m app.cli seed                           # reset every user's dashboard
uv run python -m app.cli --fake chat riya "make it weekly"
uv run python -m app.cli show riya                      # print a user's dashboard + numbers
uv run python -m app.cli query anjali '{"metrics": ["net_revenue"], "dimensions": ["city"]}'
uv run python -m app.cli --fake eval                    # the scored checks, all offline
"""

from __future__ import annotations

import argparse
import json
import sys

from app.core.config import Settings, get_settings
from app.core.logging import setup_logging


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # ₹ on a Windows console
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__.split("\n")[0])
    parser.add_argument("--fake", action="store_true", help="use the scripted offline model")
    sub = parser.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="build the warehouse")
    g.add_argument("--customers", type=int, default=None)
    g.add_argument("--seed", type=int, default=None)

    sub.add_parser("seed", help="reset every demo user's dashboard to their first request")

    c = sub.add_parser("chat", help="send one request to a user's agent")
    c.add_argument("user")
    c.add_argument("message")

    s = sub.add_parser("show", help="print a user's dashboard with its numbers")
    s.add_argument("user")
    s.add_argument("--sql", action="store_true", help="also print each widget's SQL")

    q = sub.add_parser("query", help="run a semantic query (JSON) as a user")
    q.add_argument("user")
    q.add_argument("query")

    sub.add_parser("eval", help="run the evaluation (always offline)")

    args = parser.parse_args(argv)
    settings = get_settings()
    if args.fake:
        settings = Settings(**{**settings.model_dump(), "llm": "fake"})
    setup_logging("WARNING")

    if args.cmd == "generate":
        return _generate(settings, args.customers, args.seed)
    if args.cmd == "eval":
        from app.services.evaluate import print_report, run_eval

        checks = run_eval()
        return print_report(checks)

    from app.container import build_agent, build_layer, ensure_warehouse, seed_dashboards
    from app.dashboards.store import DashboardStore

    ensure_warehouse(settings)
    layer = build_layer(settings)
    store = DashboardStore(settings.dashboards_dir)
    if args.cmd == "seed":
        for user, status in seed_dashboards(layer, store, only_missing=False).items():
            print(f"  {user:<8} {status}")
        return 0
    seed_dashboards(layer, store, only_missing=True)
    if args.cmd == "chat":
        reply = build_agent(settings, layer).chat(args.user, args.message)
        for step in reply.steps:
            print(f"  {'ok ' if step['ok'] else 'ERR'} {step['name']}: {step['summary']}")
        print(f"\n{reply.reply}")
        return 0
    if args.cmd == "show":
        return _show(layer, store, args.user, args.sql)
    from app.semantic.query import SemanticQuery

    result = layer.run(SemanticQuery.model_validate_json(args.query), layer.user(args.user))
    print(result.compiled.display_sql(), "\n")
    for row in result.rows:
        print(row)
    for note in result.compiled.notes:
        print("note:", note)
    return 0


def _generate(settings: Settings, customers: int | None, seed: int | None) -> int:
    from app.warehouse.generate import build_warehouse

    summary = build_warehouse(
        settings.warehouse_path,
        customers or settings.warehouse_customers,
        seed if seed is not None else settings.warehouse_seed,
    )
    print(f"Warehouse {summary.path} built in {summary.seconds}s:")
    for table, rows in summary.tables.items():
        print(f"  {table:<22}{rows:>9,} rows")
    return 0


def _fmt(value: object, fmt: str) -> str:
    if value is None:
        return "-"
    if fmt == "percent":
        return f"{float(value) * 100:.1f}%"
    if fmt == "inr":
        return f"₹{float(value):,.0f}"
    return f"{float(value):,.0f}" if isinstance(value, int | float) else str(value)


def _show(layer, store, user_id: str, sql: bool) -> int:
    from app.dashboards.spec import render

    record = store.load(user_id)
    if record is None:
        print(f"No dashboard for {user_id}.")
        return 1
    user = layer.user(user_id)
    d = record.dashboard
    print(f"{d.title} ({user.name}, {user.role}; sees {user.access_summary()})")
    if d.filters:
        print("Filters:", "; ".join(f"{f.dimension} {f.op} {f.values}" for f in d.filters))
    for item in render(d, layer, user):
        w = item["widget"]
        print(f"\n[{w['type']}] {w['title']}")
        if "error" in item:
            print("  error:", item["error"])
            continue
        data = item["data"]
        for row in data["rows"][:12]:
            cells = []
            for col in data["columns"]:
                base = col.removesuffix("__previous")
                fmt = layer.model.metrics[base].format if base in layer.model.metrics else ""
                cells.append(f"{col}={_fmt(row.get(col), fmt)}")
            print("  " + "  ".join(cells))
        if len(data["rows"]) > 12:
            print(f"  ... {len(data['rows']) - 12} more rows")
        for note in data["notes"]:
            print("  note:", note)
        if sql:
            print("  " + data["sql"].replace("\n", "\n  "))
    print(f"\nHistory: {json.dumps([h.request for h in record.history])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
