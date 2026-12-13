import type { RenderedWidget } from "../types";

/** What an analyst should learn from: the governed query a widget is bound to, and the
 * SQL the semantic layer compiled from it for this user. */
export function QueryInspector({ item, onClose }: { item: RenderedWidget; onClose: () => void }) {
  const { query, data, error } = item;
  const compact = prune(query);
  return (
    <section className="card inspector">
      <header className="card-head">
        <h2>{item.widget.title}</h2>
        <button className="link" onClick={onClose}>
          close
        </button>
      </header>
      <h4>Semantic query</h4>
      <p className="muted small">What the agent asked for. No SQL, no user: those are not its to choose.</p>
      <pre>{JSON.stringify(compact, null, 2)}</pre>
      {data && (
        <>
          <h4>Compiled SQL</h4>
          <p className="muted small">
            Written by the semantic layer for this user · {data.row_count} rows · {data.ms} ms ·{" "}
            {data.time_range.start} to {data.time_range.end}
            {data.previous_range && ` vs ${data.previous_range.start} to ${data.previous_range.end}`}
          </p>
          <pre className="sql">{data.sql}</pre>
          {data.notes.length > 0 && (
            <ul className="notes">
              {data.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </>
      )}
      {error && <p className="error">{error}</p>}
    </section>
  );
}

/** Drop nulls and empty lists so the query reads like what was asked. */
function prune(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(prune);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value)
        .filter(([, v]) => v !== null && !(Array.isArray(v) && v.length === 0))
        .map(([k, v]) => [k, prune(v)]),
    );
  }
  return value;
}
