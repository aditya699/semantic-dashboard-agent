# The semantic layer

The semantic layer is the contract between the data team and everyone else, including
every AI agent. It says which numbers exist, what each one means, and how to compute it.
In this repo it is one YAML file, [`server/app/config/semantic_model.yaml`](../server/app/config/semantic_model.yaml),
and one compiler, [`server/app/semantic/compiler.py`](../server/app/semantic/compiler.py).

Why bother, when a model can write SQL? Because "revenue" written by twenty agents for
twenty people is twenty different numbers. One returns are in, one the discount is out,
one joins order lines to orders and double counts. With a semantic layer, `net_revenue`
is defined once, reviewed once, and every dashboard in the company agrees.

## The file

### Facts

A fact is a table metrics are computed from, plus the dimension tables that can be joined
to it.

```yaml
facts:
  sales:
    table: fact_order_lines
    alias: line
    time_column: ord.order_date
    where: ord.status = 'delivered'          # applies to every sales metric
    joins:
      ord:  { table: fact_orders,  condition: ord.order_id = line.order_id }
      cust: { table: dim_customer, condition: cust.customer_id = ord.customer_id }
      chan: { table: dim_channel,  condition: chan.channel_id = cust.acquisition_channel_id }
      prod: { table: dim_product,  condition: prod.product_id = line.product_id }
```

The compiler only adds the joins a query needs (net revenue by month never touches
`dim_customer`). It finds them from the aliases the expressions use.

The sales fact is at **order-line** grain so revenue can be split by product. That is why
`orders` is `COUNT(DISTINCT ord.order_id)` and never `COUNT(*)`: the classic double-count
is fixed once, in the definition.

### Dimensions

```yaml
  channel:
    label: Acquisition channel
    description: How the customer was first acquired...
    sql: { sales: chan.channel_name, marketing: chan.channel_name }
```

`sql` maps each fact to the expression for this dimension on that fact. A dimension a fact
does not list cannot be used with that fact's metrics: marketing spend has no segment, so
"CAC by segment" is refused with a message saying CAC is only available by channel.

### Metrics

| type | fields | example |
|---|---|---|
| `sum` | `fact`, `sql` | `net_revenue = SUM(line.net_amount)` |
| `count_distinct` | `fact`, `sql` | `new_customers = COUNT(DISTINCT CASE WHEN ord.is_first_order THEN ord.customer_id END)` |
| `ratio` | `numerator`, `denominator` (base metrics) | `aov = net_revenue / orders`, `cac = marketing_spend / new_customers` |
| `growth` | `of` (a base metric) | `revenue_growth_pct` = this period / previous period - 1 |

Every metric also has a `label`, a `format` (`inr`, `number`, `percent`), a `description`
(the agent reads it) and `synonyms` (used to suggest the closest metric when someone asks
for one that does not exist: "gmv" suggests `net_revenue`).

A ratio is computed **after** aggregation (sum of revenue / count of orders), never as an
average of per-row ratios. A ratio can span two facts: CAC divides marketing spend by new
customers, so the compiler aggregates each fact separately and joins them on the shared
keys.

## The query

What an agent (or a widget, or the API) sends:

```json
{
  "metrics": ["revenue_growth_pct", "net_revenue"],
  "dimensions": ["segment"],
  "filters": [{"dimension": "region", "op": "in", "values": ["South"]}],
  "grain": null,
  "time_range": {"preset": "last_6_months"},
  "compare": null,
  "order_by": [{"field": "revenue_growth_pct", "direction": "desc"}],
  "limit": 10
}
```

- `grain`: `day`, `week`, `month`, `quarter`, `year`; adds a `period` column.
- `time_range`: a preset (`last_30_days`, `last_90_days`, `last_6_months`,
  `last_12_months`, `year_to_date`, `all_time`) counted back from the last day of data,
  or explicit `start`/`end`. Month presets are whole calendar months.
- `compare`: `previous_period` or `previous_year`; adds `<metric>__previous` columns.
  Only on totals (no grain); over time, use a growth metric.
- There is no field for SQL and no field for the user. Both are refused if sent.

## What the compiler does

1. **Validates** every name and value. Unknown metric: an error naming the three closest
   defined metrics. Misspelt value: "Did you mean 'Maharashtra'?".
2. **Applies row-level access** from the user record (`users.yaml`), not from the query:
   - adds `region IN ('West')` to every fact CTE for a West-only user;
   - refuses a filter that asks for values outside it (rather than quietly returning
     nothing, which an agent might misreport as "no sales in North");
   - refuses metrics from a fact that cannot be filtered by the restricted dimension
     (marketing spend has no region, so a regional manager gets no CAC).
3. **Resolves time**: presets to dates; for growth over a grain, scans one extra period
   back so the first period shown has a value.
4. **Writes SQL** as readable CTEs, one per fact, then `joined`, then `metrics`, then the
   final select. Every value is a bound parameter (`$p0`); the UI and the CLI show a
   version with the values written in, which you can paste into a DuckDB shell.

```sql
WITH sales AS (
  SELECT CAST(date_trunc('month', ord.order_date) AS DATE) AS period,
         cust.city AS city,
         SUM(line.net_amount) AS net_revenue
  FROM fact_order_lines line
  JOIN fact_orders ord ON ord.order_id = line.order_id
  JOIN dim_customer cust ON cust.customer_id = ord.customer_id
  WHERE ord.status = 'delivered'
    AND ord.order_date >= DATE '2026-08-01'
    AND ord.order_date < DATE '2026-12-01'
    AND cust.region IN ('West')  -- row-level access (anjali)
  GROUP BY ALL
),
metrics AS (
  SELECT *,
         net_revenue / NULLIF(LAG(net_revenue) OVER (PARTITION BY city ORDER BY period), 0) - 1 AS revenue_growth_pct
  FROM sales
)
SELECT period, city, net_revenue, revenue_growth_pct
FROM metrics
WHERE period >= DATE '2026-09-01'
ORDER BY period ASC NULLS LAST, city ASC
LIMIT 500
```

## Adding a metric

Say finance wants **revenue per active customer**:

```yaml
  revenue_per_customer:
    label: Revenue per customer
    format: inr
    type: ratio
    numerator: net_revenue
    denominator: active_customers
    description: Net revenue per customer who ordered in the period.
    synonyms: [arpu, revenue per user]
```

Restart the server. Every user's agent, the MCP server and the API can use it at once,
and nobody can compute it differently. If you add a metric on a new table, add the table
as a fact (or a join on an existing fact) first; loading fails at startup if an expression
uses an alias the fact does not declare.

## Adding a restricted user

```yaml
  priya:
    name: Priya Iyer
    role: Category Manager, Personal Care
    access:
      category: [Personal Care]
```

Priya now sees only personal care rows in every query, can still use every sales metric,
and cannot use marketing spend (it has no category).
