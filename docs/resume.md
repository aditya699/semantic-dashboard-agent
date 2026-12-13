# Putting this on your CV

Interviewers remember a project with a clear problem, a design decision you can defend,
and a way you proved it works. Use the numbers **you** get from `python -m app.cli --fake
eval` and be ready to explain each one.

## Example bullets

> Built a self-serve analytics agent on a **governed semantic layer** (15 metrics, 9
> dimensions, YAML) over a DuckDB star schema: each employee describes the dashboard they
> want in plain language and an LLM agent (Anthropic tool use) builds and edits a validated
> JSON spec, with every widget bound to a semantic query, never raw SQL.

> Wrote a semantic-query compiler (metrics, dimensions, filters, time grains, period
> comparisons, cross-fact ratios like CAC) that emits readable, parameterised SQL and
> enforces **row-level access** per user in the compiler, so no prompt can widen it;
> verified with prompt-injection tests ("ignore my access restrictions").

> Designed an evaluation harness that checks every dashboard number against independent
> hand-written SQL, access-control escapes, refusals for undefined metrics, and planted
> business stories (a fast-growing segment, a channel losing repeat customers, the Diwali
> spike): **47/47 checks** in CI, offline, with a scripted model.

> Exposed the same governed tools as an **MCP server**, so employees with Claude Code,
> Cursor or Codex use their own agent on the company's semantic layer.

## Questions to be ready for

- *Why not let the model write SQL?* Twenty agents writing "revenue" give twenty numbers.
  A semantic layer defines each metric once; the model only chooses which metric, which
  slice, which time. It also makes access control enforceable: there is one place SQL is
  written.
- *Where is row-level access enforced, and why there?* In the compiler, from the user
  record, on every fact CTE. A model can be talked into anything; the compiler cannot. It
  refuses filters outside the user's rows instead of silently returning nothing, because
  an agent would report "no sales in North" as a fact.
- *Why does the regional manager get no CAC?* Marketing spend has no region, so the
  compiler cannot prove the number is hers to see. Refusing is the safe default.
- *How do you know the numbers are right?* The eval compares widgets with SQL written by
  hand against the raw tables, not reusing the semantic model. Writing it found a real
  bug in the data generator.
- *Why patches instead of regenerating the whole dashboard?* Smaller, checkable, and the
  user sees exactly what changed ("Set 2 widgets to weekly"). All-or-nothing, with undo.
- *What happens when the metric does not exist?* A refusal naming the closest defined
  metrics (`gmv` → `net_revenue`), and nothing on the dashboard changes. Adding a metric is
  a reviewed change to the YAML, not something an agent improvises.
- *What would you change for production?* Auth from SSO instead of a user id in the URL; a
  real warehouse (Snowflake, BigQuery) behind the same compiler; the dashboard store in a
  database; a remote MCP server with OAuth instead of stdio; query cost limits and caching.
