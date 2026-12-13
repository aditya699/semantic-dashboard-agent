# How it works

```
server/
  app/
    warehouse/generate.py      the fictional D2C brand: a seeded simulation into DuckDB
    config/semantic_model.yaml facts, dimensions, metrics: the only vocabulary there is
    config/users.yaml          the demo users and their row-level access
    semantic/model.py          load + validate the YAML
    semantic/query.py          the semantic query (no SQL field, no user field)
    semantic/compiler.py       validate, apply row-level access, write the SQL
    semantic/layer.py          run a query as a user against the warehouse
    dashboards/spec.py         the dashboard spec, its rules, merging dashboard filters
    dashboards/patch.py        named edits: set_grain, set_filter, add_widget, ...
    dashboards/store.py        one JSON file per user, with versions for undo
    agent/tools.py             the 7 tools (shared with the MCP server)
    agent/prompts.py           the system prompt (+ the catalog) and the user context
    agent/harness.py           the tool-use loop
    llm/anthropic_client.py    Claude (Messages API)
    llm/scripted.py            the offline model: replays llm/scripted/*.json
    services/evaluate.py       `cli eval`
    mcp_server.py              the same tools over MCP (stdio)
    main.py                    FastAPI
    cli.py                     command line
client/                        React + Vite + recharts
```

## The data

`cli generate` simulates customers of Haldi & Hive, a made-up brand selling snacks,
drinks, personal care and home products in 14 Indian cities. Each customer is acquired
on a day, through a channel, in a segment and a city; places a first order; and comes
back with a probability that depends on who they are. Order lines get products by
segment taste, discounts (20% in the festive season), and 5% of orders are returned.
Marketing spend is what each channel paid for the customers it brought in, plus noise.

The simulation starts 18 months before the data window (Dec 2024 to Nov 2026), so the
first month already has returning customers. Three stories are planted:

| Story | How it is planted | Where it shows |
|---|---|---|
| Young Parents in the South are the growth story | that cell's new customers grow ~9%/month, everything else ~1.5% | Riya's growth bar and table |
| Instagram Ads customers stopped coming back | their repeat probability falls for every cohort since early 2025, and the channel gets pricier | Kabir's repeat-rate line, CAC |
| The festive season spikes | two weeks before Diwali: 2.2x new customers, extra orders from recent customers | Vikram's revenue trend |

## One request

1. The client posts `{"message": "make it weekly"}` to `/api/users/riya/chat`.
   The user id stands in for a login; nothing after this point lets the model change it.
2. The harness builds one user message: who Riya is, her access, the data's date range,
   her current dashboard spec, and the request. The system prompt (rules + the semantic
   catalog) is the same for everyone, so it caches.
3. Loop: call the model with the 7 tools. For each `tool_use` block, run the tool as Riya
   and send back a `tool_result` (`is_error: true` on failure, with a message the model
   can act on). All results of one turn go back in one message. Stop when the model
   answers without a tool call, or after `MAX_AGENT_TURNS`.
4. `patch_dashboard` applies the operations to a copy of the spec, then
   `validate_spec` checks the shape rules and **compiles every widget's query for Riya**.
   Only a valid spec is saved; the previous one is kept for undo.
5. The response carries the reply, the tool calls (shown under the reply in the chat), and
   the re-rendered dashboard: every widget's query run through the semantic layer.

Each request is a fresh conversation that carries the current spec. Follow-ups work
because the spec is the state, not the chat transcript.

## The dashboard spec

```json
{
  "title": "Segment growth",
  "description": "...",
  "time_range": {"preset": "last_12_months"},
  "filters": [{"dimension": "state", "op": "in", "values": ["Maharashtra"]}],
  "widgets": [
    {"id": "growth_by_segment", "type": "bar", "title": "Revenue growth by segment",
     "query": {"metrics": ["revenue_growth_pct"], "dimensions": ["segment"],
               "time_range": {"preset": "last_6_months"}}}
  ]
}
```

- Dashboard `filters` apply to every widget that can take them. A widget whose metric
  cannot be split that way (a state filter on CAC) is left unfiltered **with a visible
  note**, rather than silently ignoring the filter or breaking the dashboard.
- Dashboard `time_range` is the default for widgets without their own.
- The client draws each widget type generically; the agent never writes UI code.

| widget | rules |
|---|---|
| kpi | one metric, no dimensions, no grain; `compare` shows the change |
| line | a grain; at most one dimension; with a dimension, one metric |
| bar | exactly one dimension, no grain, up to two metrics |
| table | anything |

## The offline model

`LLM=fake` swaps Claude for `llm/scripted.py`, which replays hand-written conversations
from `llm/scripted/*.json` (see the README there). The tools, validation, compiler,
access rules and DuckDB all run for real; only the model's choices are scripted. It stops
at the first tool error and reports it, which is where the demo's refusals come from.
Prompts with no script get a list of the prompts it knows.

The starting dashboards are always built this way (on first start, or with `cli seed`),
so every clone starts from the same four dashboards with or without a key.

## The evaluation

`cli --fake eval` builds a fresh warehouse in a temp folder, seeds the four dashboards,
and runs 47 checks in six groups. The interesting group is **numbers**: each widget is
compared with SQL written by hand against the raw tables, which does not reuse the
semantic model. For example, the reference finds a customer's first order with
`ROW_NUMBER()` instead of trusting the `is_first_order` flag. (Building that check found a
real inconsistency in the generator's first-order date, which is now fixed.)

## What the harness deliberately does not do

- Stream tokens to the browser. A request is a few seconds; the UI shows "Working…".
- Keep chat history across requests. The spec is the memory.
- Let the model write SQL, choose the user, or see rows outside the user's access.
