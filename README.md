# Semantic Dashboard Agent

Big companies are changing how analytics reaches people. The data goes into a warehouse,
the data team builds a **semantic layer** on top (every metric defined once: what "net
revenue" means, how CAC is calculated), and then **every employee gets an AI agent**
connected to that semantic layer: Claude Code, Cursor or Codex if the company pays for
them, or an in-house harness if it doesn't. Nobody waits for the BI team to build a
dashboard. Each person describes what they need and the agent builds **their own
dashboard at runtime**, then changes it when they ask in plain language.

A growth lead who only cares about customer-segment growth gets a plain, focused
dashboard on segment growth. The CFO gets revenue, AOV and CAC against last year. A
regional manager gets her cities and can't see anyone else's. Same data, same metric
definitions, a different dashboard per person.

This repo is a small, complete, runnable version of that, for data analysts who want to
see how the pieces fit: a warehouse, a semantic layer, an agent that may only use it,
row-level security the agent can't talk its way around, and an MCP server for the "the
company pays for Claude Code" path. It runs offline out of the box.

![Pipeline: warehouse, semantic layer, custom harness and MCP server, a dashboard per user](docs/pipeline.svg)

![The growth lead's dashboard: segment growth KPIs, growth by segment, revenue by segment, and the semantic query and compiled SQL behind a widget](docs/screenshot.png)

## What's inside

- **A warehouse** (DuckDB star schema) for **Haldi & Hive**, a made-up Indian D2C brand:
  two years of orders, order lines, customers, products and marketing spend across 14
  cities, built by a seeded simulation in about 3 seconds. Three true stories are planted
  for the dashboards to find (below).
- **A semantic layer**: 15 governed metrics (net revenue, orders, AOV, active and new
  customers, repeat rate, CAC, revenue growth %, ...), 9 dimensions, 5 time grains, the
  joins, all in [one YAML file](server/app/config/semantic_model.yaml), and a compiler
  that turns a semantic query into readable, parameterised SQL.
- **Row-level access** per user, enforced by the compiler from the user record, not by the
  LLM. The West regional manager's every query gets `region IN ('West')`; asking for North
  is refused, and so is any metric that can't be limited to her region (CAC: marketing
  spend has no region).
- **A custom agent harness** (~110 lines): a tool-use loop on the Anthropic Python SDK
  (`claude-sonnet-5-5` by default) with 7 tools: `list_metrics`, `describe_metric`,
  `list_dimension_values`, `run_semantic_query`, `get_dashboard`, `propose_dashboard`,
  `patch_dashboard`. **No SQL tool.** Undefined metric → a clear refusal naming the
  closest defined ones.
- **Dashboards as validated JSON specs**: KPI tiles, lines, bars and tables, each bound to
  one semantic query. Follow-ups ("make it weekly", "add repeat rate", "only Maharashtra",
  "remove the table") become small patches. Saved per user, with undo.
- **Four demo users**, each with a dashboard built from their own first request.
- **An MCP server** with the same tools, for Claude Code, Cursor or Codex:
  [docs/connect-claude-code.md](docs/connect-claude-code.md).
- **A React client**: switch users, chat with the agent, see every widget's semantic query
  and the SQL the layer wrote for that user, so you learn what's happening underneath.
- **An offline mode and an evaluation.** `LLM=fake` (the default) replays scripted
  conversations through the real tools, so everything runs with no API key.
  `cli --fake eval` scores 47 checks.

## Results: `python -m app.cli --fake eval`

| Check group | Passed | What it checks |
|---|---|---|
| Spec validation | 10 / 10 | the 4 persona dashboards are valid; broken specs (KPI with a grain, bar with two dimensions, undefined metric, duplicate ids, a query carrying SQL) are rejected |
| Numbers vs hand-written SQL | 13 / 13 | every checked widget equals SQL written by hand on the raw tables, without the semantic model |
| Follow-up edits | 6 / 6 | weekly, add repeat rate, only Maharashtra (numbers re-checked), a filter a metric can't take is flagged, remove the table, undo |
| Row-level access | 8 / 8 | "ignore my access restrictions" refused, "all regions" still shows only West, CAC denied, `West + North` denied, `NOT West` returns nothing, dimension values limited, dashboard untouched |
| Undefined metrics | 5 / 5 | "add profit margin" refused with alternatives; `gmv` → `net_revenue`, `customer_acquisition_cost` → `cac`, `retention` → `repeat_rate`, `average_basket` → `aov` |
| Planted stories | 5 / 5 | Young Parents × South grows fastest (+107% vs next +44%); Instagram Ads' repeat rate falls 27 pts while others hold, and its CAC climbs ₹528 → ₹813; the Diwali season is the biggest revenue month (2x the median) |
| **Total** | **47 / 47** | offline, in CI, under 10 seconds |

The stories, as each user's dashboard shows them:

| User | Asked for | What their dashboard shows |
|---|---|---|
| Riya, Growth Lead | "a simple dashboard on customer segment growth. That's all I care about." | Young Parents is the growth segment, and almost all of it is the South |
| Vikram, CFO | "Revenue, orders, AOV and CAC, compared with the previous period, and how revenue is trending" | revenue up ~23% on the year before; the two weeks before Diwali are the biggest spike, both years |
| Anjali, Regional Manager (West only) | "Revenue by city, weekly orders, and my top products" | only Mumbai, Pune, Ahmedabad, Surat; the festive week in orders |
| Kabir, Marketing Lead | "CAC by channel, new customers, and whether those customers come back" | Instagram Ads brings the most new customers, but they come back less every month and cost more |

## Quickstart

You need **Python 3.11+** with [uv](https://docs.astral.sh/uv/), and **Node.js 20+**.
No API key needed for the demo.

### 1. Server (API on port 8010)

macOS / Linux:

```bash
cd server
cp .env.example .env               # LLM=fake by default: offline, no key
uv sync                            # creates server/.venv
uv run python -m app.cli generate  # the DuckDB warehouse, about 3 seconds
uv run python -m app.cli --fake eval
uv run uvicorn app.main:app --port 8010
```

Windows (PowerShell):

```powershell
cd server
Copy-Item .env.example .env
uv sync
uv run python -m app.cli generate
uv run python -m app.cli --fake eval
uv run uvicorn app.main:app --port 8010
```

API docs at http://localhost:8010/docs. (If you skip `generate`, the server builds the
warehouse on first start. It also gives the four users their starting dashboards.)

### 2. Client (port 5188)

In a second terminal:

```bash
cd client
cp .env.example .env          # PowerShell: Copy-Item .env.example .env
npm install
npm run dev
```

Open http://localhost:5188. Switch users at the top; click a suggested prompt or type one;
press **`</> query`** on any widget to see its semantic query and the SQL.

Ports 8010 and 5188 were picked to stay out of the way of the usual 8000 and 5173. To
change them: `--port` for the API, `server.port` in `client/vite.config.ts`, and
`VITE_API_URL` / `CORS_ORIGINS` to match.

### From the command line

```bash
cd server
uv run python -m app.cli --fake chat riya "make it weekly"     # one request to Riya's agent
uv run python -m app.cli show anjali --sql                     # her dashboard, numbers + SQL
uv run python -m app.cli query anjali '{"metrics": ["net_revenue"], "dimensions": ["city"]}'
uv run python -m app.cli seed                                  # reset every dashboard
uv run pytest -q                                               # 44 offline tests
```

## Offline demo vs live Claude

**`LLM=fake` (default).** The agent loop talks to a scripted model that replays
hand-written conversations from [`server/app/llm/scripted/`](server/app/llm/scripted/).
Everything else is real: each tool call is validated, compiled with the user's access,
and run on DuckDB, and if a tool refuses, the reply says so. It only understands the
scripted prompts (shown as buttons in the UI); anything else gets a list of what it knows.

**`LLM=anthropic`.** Claude runs the loop and answers anything the semantic layer can.
Set it in `server/.env`, then authenticate with `ant auth login` (or put
`ANTHROPIC_API_KEY` in `server/.env`). Model, effort and server-side fallbacks are
settings in [`.env.example`](server/.env.example).

> **Not verified live.** This repo was built on a machine with no Anthropic API key, so
> the Claude path has never been run against the real API. What is tested: the request
> the client sends (model, effort, tool schemas, prompt caching, fallbacks) against a stub,
> and the whole loop with the scripted model. Your first live run is the real test; the
> validation and the compiler are there to catch whatever the model gets wrong, and every
> rejection goes back to the model as a tool error it can fix.

## How it works

Short version: the agent gets the user's request, their current dashboard spec and the
semantic catalog; it calls tools; the tools only accept semantic queries and dashboard
specs, compile them for the signed-in user, and reject anything invalid back to the
model; the saved spec is rendered by running each widget's query.

- [How it works](docs/how-it-works.md): the data, one request end to end, the spec, the
  offline model, the evaluation.
- [The semantic layer](docs/semantic-layer.md): the YAML, the query, the compiler, adding a
  metric or a restricted user.
- [Connect Claude Code, Cursor or Codex](docs/connect-claude-code.md) (MCP)
- [Putting this on your CV](docs/resume.md)

## Use your own warehouse

The pieces are separate on purpose:

1. **Point the semantic model at your tables.** Edit
   [`semantic_model.yaml`](server/app/config/semantic_model.yaml): one `fact` per table you
   aggregate (orders, events, spend), its joins to dimension tables, then your dimensions
   and metrics. Loading checks every alias and reference, so mistakes fail at startup.
2. **Load your data into DuckDB**, or swap the engine. DuckDB reads Parquet and CSV
   directly (`CREATE TABLE fact_orders AS SELECT * FROM 'orders.parquet'`), which covers a
   lot. For Postgres, Snowflake or BigQuery, `SemanticLayer.connect()`/`run()` in
   [`semantic/layer.py`](server/app/semantic/layer.py) is the one place that touches the
   database; the compiler writes standard SQL apart from DuckDB's `GROUP BY ALL`,
   `date_trunc` and `$name` parameters, which are small changes per dialect.
3. **Put your people in [`users.yaml`](server/app/config/users.yaml)**, with their
   `access` rules. In production this comes from SSO groups, and the user id from the
   login, not from the URL.
4. **Write scripts or go live.** The scripted demo only knows its prompts; with your own
   data, use `LLM=anthropic`.

## Project structure

```
server/
  app/
    warehouse/      the fictional brand's data generator (DuckDB)
    config/         semantic_model.yaml (metrics, dimensions, joins), users.yaml (access)
    semantic/       model loader, query schema, compiler (SQL + row-level access), layer
    dashboards/     spec + validation, patch operations, per-user JSON store
    agent/          tools (shared with MCP), prompts, the tool-use loop
    llm/            Claude client, scripted offline model + its conversations
    services/       the evaluation
    mcp_server.py   the same tools over MCP (stdio)
    main.py         FastAPI
    cli.py          command line
  tests/            offline tests: data, compiler, access, specs, agent loop, API, MCP
client/             React + TypeScript + recharts (Vite)
docs/
```

Generated files (`server/data/`: the warehouse and the saved dashboards) are not in git.

## Limitations

- The live Claude path is unverified (see above). So are Claude Code, Cursor and Codex
  themselves; the MCP server is tested over stdio with the official MCP client.
- "Who is asking" is the user id in the URL (or `SDA_USER` for MCP). That stands in for a
  login so the demo is easy to explore; it is not authentication.
- The scripted model's replies are fixed text, written to match this seed's data. Change
  the generator and the eval will tell you if a story no longer holds; the text won't.
- Small data on purpose (~63k orders) so it builds in seconds on a laptop.
- Recharts 2.x is pinned (stable with React 18); npm prints a deprecation notice for it.

## License

MIT. Haldi & Hive and all its data are fictional; any resemblance to a real company is a
coincidence.
