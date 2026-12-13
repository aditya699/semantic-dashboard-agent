import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatPeriod, formatValue, LOWER_IS_BETTER, SERIES } from "../format";
import type { DashboardView, MetricFormat, RenderedWidget, Row } from "../types";

type Formats = DashboardView["formats"];

interface Props {
  item: RenderedWidget;
  formats: Formats;
  selected: boolean;
  onInspect: () => void;
}

const fmtOf = (formats: Formats, column: string): MetricFormat | undefined =>
  formats[column.replace(/__previous$/, "")]?.format;

const labelOf = (formats: Formats, column: string): string => {
  if (column === "period") return "Period";
  const base = column.replace(/__previous$/, "");
  const label = formats[base]?.label ?? base.replace(/_/g, " ");
  return column.endsWith("__previous") ? `${label} (previous)` : label;
};

const AXIS = { fontSize: 11, fill: "#667085" };

export function WidgetCard({ item, formats, selected, onInspect }: Props) {
  const { widget, data, error } = item;
  return (
    <section className={`card widget-${widget.type}${selected ? " selected" : ""}`}>
      <header className="card-head">
        <h3>{widget.title}</h3>
        <button className="link" onClick={onInspect} title="Show the semantic query and its SQL">
          {"</>"} query
        </button>
      </header>
      {error ? (
        <p className="error">{error}</p>
      ) : data ? (
        <Body item={item} formats={formats} />
      ) : null}
      {widget.note && <p className="note">{widget.note}</p>}
      {data?.notes
        .filter((n) => n.startsWith("Not filtered") || n.includes("is partial"))
        .map((n) => (
          <p key={n} className={n.startsWith("Not filtered") ? "warn" : "note"}>
            {n}
          </p>
        ))}
    </section>
  );
}

function Body({ item, formats }: { item: RenderedWidget; formats: Formats }) {
  const { widget, data } = item;
  if (!data) return null;
  if (data.rows.length === 0) return <p className="muted">No rows.</p>;
  if (widget.type === "kpi") return <Kpi item={item} formats={formats} />;
  if (widget.type === "line") return <LineWidget item={item} formats={formats} />;
  if (widget.type === "bar") return <BarWidget item={item} formats={formats} />;
  return <TableWidget item={item} formats={formats} />;
}

function Kpi({ item, formats }: { item: RenderedWidget; formats: Formats }) {
  const metric = item.widget.query.metrics[0]!;
  const row = item.data!.rows[0]!;
  const value = row[metric];
  const previous = row[`${metric}__previous`];
  const format = fmtOf(formats, metric);
  let delta: JSX.Element | null = null;
  if (typeof value === "number" && typeof previous === "number" && previous !== 0) {
    const change = value / previous - 1;
    const good = LOWER_IS_BETTER.has(metric) ? change < 0 : change > 0;
    delta = (
      <span className={good ? "up" : "down"}>
        {change >= 0 ? "▲" : "▼"} {Math.abs(change * 100).toFixed(1)}%
        <span className="muted"> vs {formatValue(previous, format)}</span>
      </span>
    );
  }
  return (
    <div className="kpi">
      <div className="kpi-value">{formatValue(value, format)}</div>
      <div className="kpi-delta">{delta ?? <span className="muted">{item.data!.time_range.start} to {item.data!.time_range.end}</span>}</div>
    </div>
  );
}

/** Stable colour per entity: values sorted by name, so a segment keeps its colour everywhere. */
function colourFor(values: string[]): Record<string, string> {
  const sorted = [...values].sort();
  return Object.fromEntries(sorted.map((v, i) => [v, SERIES[i % SERIES.length]!]));
}

function LineWidget({ item, formats }: { item: RenderedWidget; formats: Formats }) {
  const q = item.widget.query;
  const rows = item.data!.rows;
  const dim = q.dimensions[0];
  let series: string[];
  let points: Row[];
  if (dim) {
    const metric = q.metrics[0]!;
    series = [...new Set(rows.map((r) => String(r[dim])))];
    const byPeriod = new Map<string, Row>();
    for (const r of rows) {
      const key = String(r.period);
      const point = byPeriod.get(key) ?? { period: key };
      point[String(r[dim])] = r[metric] ?? null;
      byPeriod.set(key, point);
    }
    points = [...byPeriod.values()];
  } else {
    series = q.metrics;
    points = rows;
  }
  const colours = dim ? colourFor(series) : Object.fromEntries(series.map((s, i) => [s, SERIES[i]!]));
  const format = fmtOf(formats, q.metrics[0]!);
  return (
    <ResponsiveContainer width="100%" height={240}>
      <LineChart data={points} margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
        <CartesianGrid stroke="#eef0f3" vertical={false} />
        <XAxis dataKey="period" tickFormatter={(v) => formatPeriod(v, q.grain)} tick={AXIS} minTickGap={16} />
        <YAxis tickFormatter={(v) => formatValue(v, format, true)} tick={AXIS} width={64} />
        <Tooltip
          formatter={(v, name) => [formatValue(v, format), dim ? name : labelOf(formats, String(name))]}
          labelFormatter={(v) => formatPeriod(v, q.grain)}
        />
        {series.length > 1 && (
          <Legend
            iconType="plainline"
            wrapperStyle={{ fontSize: 12 }}
            formatter={(v) => (dim ? v : labelOf(formats, String(v)))}
          />
        )}
        {series.map((s) => (
          <Line key={s} dataKey={s} stroke={colours[s]} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

function BarWidget({ item, formats }: { item: RenderedWidget; formats: Formats }) {
  const q = item.widget.query;
  const dim = q.dimensions[0]!;
  const rows = item.data!.rows;
  const format = fmtOf(formats, q.metrics[0]!);
  const height = Math.max(140, rows.length * 34 + 40);
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 16, bottom: 0, left: 4 }} barGap={2}>
        <CartesianGrid stroke="#eef0f3" horizontal={false} />
        <XAxis type="number" tickFormatter={(v) => formatValue(v, format, true)} tick={AXIS} />
        <YAxis type="category" dataKey={dim} tick={AXIS} width={128} />
        <Tooltip formatter={(v, name) => [formatValue(v, fmtOf(formats, String(name))), labelOf(formats, String(name))]} />
        {q.metrics.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} formatter={(v) => labelOf(formats, String(v))} />}
        {q.metrics.map((m, i) => (
          <Bar key={m} dataKey={m} fill={SERIES[i]} radius={[0, 4, 4, 0]} maxBarSize={18} isAnimationActive={false} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

function TableWidget({ item, formats }: { item: RenderedWidget; formats: Formats }) {
  const { columns, rows } = item.data!;
  const grain = item.widget.query.grain;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c} className={formats[c.replace(/__previous$/, "")] ? "num" : ""}>
                {labelOf(formats, c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {columns.map((c) => (
                <td key={c} className={fmtOf(formats, c) ? "num" : ""}>
                  {c === "period" ? formatPeriod(r[c], grain) : formatValue(r[c], fmtOf(formats, c))}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
