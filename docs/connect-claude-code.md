# Connect Claude Code, Cursor or Codex

If your company pays for a coding agent, employees don't need the in-app agent at all:
they point their own agent at the semantic layer. `server/app/mcp_server.py` exposes the
same seven tools over MCP (stdio), with the same rules: no SQL tool, row-level access for
the signed-in user, and the same dashboard store, so a dashboard built from Claude Code
appears in the web app.

| Tool | What it does |
|---|---|
| `list_metrics` | metrics, dimensions, grains, date range, and what you may see |
| `describe_metric` | one metric's definition and formula; closest metrics if undefined |
| `list_dimension_values` | e.g. the states you can see |
| `run_semantic_query` | ask a question; get rows and the SQL that ran |
| `get_dashboard` | your saved dashboard spec |
| `propose_dashboard` | create or replace your dashboard |
| `patch_dashboard` | change it ("make it weekly", "only Maharashtra") |

## What was and wasn't tested

- **Tested** (`server/tests/test_mcp.py`, runs in CI): the server is started as a
  subprocess and driven over stdio with the official `mcp` Python client, the way the
  clients below start it. It lists the tools, runs a query as the West-only manager and
  gets only West rows, gets "Access denied" for CAC, and gets the closest metrics for
  `profit_margin`.
- **Not tested**: the actual Claude Code, Cursor and Codex apps. The configs below follow
  each tool's documented MCP setup, but they were not run on the machine this repo was
  built on. If one does not work as written, check that tool's current MCP docs; the
  command itself (`uv run python -m app.mcp_server` in `server/`) is the part that is
  tested.

## Before you start

Do the quickstart in the README up to `cli generate` so `server/.venv` and the warehouse
exist. Use the **absolute** path to your `server/` folder below (shown as
`/path/to/semantic-dashboard-agent/server`; on Windows something like
`C:/Users/you/semantic-dashboard-agent/server`).

`SDA_USER` picks who you are: `riya` (growth lead), `vikram` (CFO), `anjali` (West
regional manager, restricted) or `kabir` (marketing lead). In a company this would come
from the employee's login (an OAuth token on a remote MCP server), never from a setting
the user can change. Here it is an environment variable to keep the demo simple.

## Claude Code

```bash
claude mcp add semantic-dashboard --env SDA_USER=riya -- \
  uv --directory /path/to/semantic-dashboard-agent/server run python -m app.mcp_server
```

Or commit a `.mcp.json` at the root of a project so the whole team gets it:

```json
{
  "mcpServers": {
    "semantic-dashboard": {
      "command": "uv",
      "args": ["--directory", "/path/to/semantic-dashboard-agent/server",
               "run", "python", "-m", "app.mcp_server"],
      "env": { "SDA_USER": "riya" }
    }
  }
}
```

Then, in Claude Code: `/mcp` should list `semantic-dashboard`. Try:

> Using the semantic-dashboard tools, which customer segment grew fastest in the last 6
> months, and where? Then add a bar chart of it to my dashboard.

Refresh the web app on Riya: the new widget is there.

## Cursor

Settings → MCP → Add new server, or put the same `mcpServers` block as above in
`.cursor/mcp.json` in your project (or `~/.cursor/mcp.json` for every project).

## Codex CLI

In `~/.codex/config.toml`:

```toml
[mcp_servers.semantic-dashboard]
command = "uv"
args = ["--directory", "/path/to/semantic-dashboard-agent/server", "run", "python", "-m", "app.mcp_server"]
env = { SDA_USER = "riya" }
```

## Try the access rules

Switch `SDA_USER` to `anjali` and ask your agent for North region revenue, or for CAC.
Whatever the agent tries, the tool answers "Access denied": the restriction lives in the
compiler, not in the prompt.

## Without uv

```bash
cd /path/to/semantic-dashboard-agent/server
.venv/bin/python -m app.mcp_server          # Windows: .venv\Scripts\python -m app.mcp_server
```

Use that interpreter path as `command` and `["-m", "app.mcp_server"]` as `args`, and set
the working directory (or `DATA_DIR`) so it finds `data/warehouse.duckdb`.

Note: `DATA_DIR` defaults to `server/data` relative to the code, not to the current
directory, so the server finds the same warehouse and dashboards as the web app from any
working directory.
