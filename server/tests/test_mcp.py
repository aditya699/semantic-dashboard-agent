"""Start the MCP server as a subprocess over stdio and talk to it with the official client,
the way Claude Code, Cursor or Codex would."""

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def test_mcp_server_over_stdio(tmp_path, warehouse):
    data = tmp_path / "data"
    data.mkdir()
    (data / "warehouse.duckdb").write_bytes(warehouse.read_bytes())
    env = {**os.environ, "DATA_DIR": str(data), "SDA_USER": "anjali"}

    async def session():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "app.mcp_server"], env=env
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as s:
            await s.initialize()
            names = [t.name for t in (await s.list_tools()).tools]
            ok = await s.call_tool(
                "run_semantic_query", {"query": {"metrics": ["orders"], "dimensions": ["region"]}}
            )
            denied = await s.call_tool("run_semantic_query", {"query": {"metrics": ["cac"]}})
            refused = await s.call_tool("describe_metric", {"name": "profit_margin"})
            return names, ok, denied, refused

    names, ok, denied, refused = asyncio.run(session())
    assert "run_semantic_query" in names and "patch_dashboard" in names
    assert not any("sql" in n.lower() for n in names if n != "run_semantic_query")
    assert [r["region"] for r in json.loads(ok.content[0].text)["rows"]] == ["West"]
    assert denied.isError and "Access denied" in denied.content[0].text
    assert refused.isError and "Closest defined metrics" in refused.content[0].text
