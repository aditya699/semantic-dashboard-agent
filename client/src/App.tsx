import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { ChatPanel, type ChatMessage } from "./components/ChatPanel";
import { QueryInspector } from "./components/QueryInspector";
import { WidgetCard } from "./components/WidgetCard";
import { describeRange } from "./format";
import type { DashboardView, Health, User } from "./types";

const params = new URLSearchParams(window.location.search);
const initialUser = params.get("user") ?? "riya";
// ?inspect=<widget id> opens that widget's query on load (handy for links and screenshots).
let initialInspect = params.get("inspect");

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [users, setUsers] = useState<User[]>([]);
  const [userId, setUserId] = useState(initialUser);
  const [view, setView] = useState<DashboardView | null>(null);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [chats, setChats] = useState<Record<string, ChatMessage[]>>({});
  const [inspect, setInspect] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.health(), api.users()])
      .then(([h, u]) => {
        setHealth(h);
        setUsers(u);
      })
      .catch((e: Error) => setError(`Cannot reach the API (${e.message}). Is the server running on port 8010?`));
  }, []);

  const load = useCallback((id: string) => {
    setInspect(null);
    Promise.all([api.dashboard(id), api.suggestions(id)])
      .then(([v, s]) => {
        setView(v);
        setSuggestions(s);
        setError(null);
        if (initialInspect) {
          setInspect(initialInspect);
          initialInspect = null;
        }
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    load(userId);
    const url = new URL(window.location.href);
    url.searchParams.set("user", userId);
    window.history.replaceState(null, "", url);
  }, [userId, load]);

  const addMessage = (m: ChatMessage) =>
    setChats((c) => ({ ...c, [userId]: [...(c[userId] ?? []), m] }));

  const send = async (text: string) => {
    addMessage({ role: "user", text });
    setBusy(true);
    try {
      const { reply, view: next } = await api.chat(userId, text);
      addMessage({ role: "agent", text: reply.reply, steps: reply.steps });
      setView(next);
    } catch (e) {
      addMessage({ role: "agent", text: `Error: ${(e as Error).message}` });
    } finally {
      setBusy(false);
    }
  };

  const act = async (fn: (id: string) => Promise<DashboardView>) => {
    try {
      setView(await fn(userId));
      setInspect(null);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const user = users.find((u) => u.id === userId);
  const dash = view?.dashboard;
  const kpis = view?.widgets.filter((w) => w.widget.type === "kpi") ?? [];
  const charts = view?.widgets.filter((w) => w.widget.type === "line" || w.widget.type === "bar") ?? [];
  const tables = view?.widgets.filter((w) => w.widget.type === "table") ?? [];
  const inspected = view?.widgets.find((w) => w.widget.id === inspect);
  const card = (w: NonNullable<typeof view>["widgets"][number]) => (
    <WidgetCard
      key={w.widget.id}
      item={w}
      formats={view!.formats}
      selected={w.widget.id === inspect}
      onInspect={() => setInspect(w.widget.id === inspect ? null : w.widget.id)}
    />
  );

  return (
    <div className="page">
      <header className="top">
        <div>
          <h1>Semantic Dashboard Agent</h1>
          <p className="sub">
            Haldi &amp; Hive <span className="muted">(a fictional D2C brand)</span> · every employee builds
            their own dashboard, in plain language, on one governed semantic layer
          </p>
        </div>
        {health && (
          <span className={`badge ${health.llm}`}>
            {health.llm === "fake" ? "Offline demo · scripted model" : `Claude · ${health.model}`}
          </span>
        )}
      </header>

      <nav className="users">
        {users.map((u) => (
          <button
            key={u.id}
            className={`user${u.id === userId ? " active" : ""}`}
            onClick={() => setUserId(u.id)}
          >
            <strong>{u.name}</strong>
            <span>{u.role}</span>
            <em className={u.access === "all rows" ? "" : "restricted"}>sees {u.access}</em>
          </button>
        ))}
      </nav>

      {error && <p className="error banner">{error}</p>}

      <div className="layout">
        <main>
          {dash ? (
            <>
              <div className="dash-head">
                <div>
                  <h2 className="dash-title">{dash.title}</h2>
                  <p className="muted">{dash.description}</p>
                  <div className="pills">
                    <span className="pill">{describeRange(dash.time_range)}</span>
                    {dash.filters.map((f) => (
                      <span key={f.dimension} className="pill filter">
                        {f.dimension} {f.op === "not_in" ? "not " : ""}= {f.values.join(", ")}
                      </span>
                    ))}
                    {user && user.access !== "all rows" && (
                      <span className="pill access" title="Row-level access, enforced by the semantic layer">
                        🔒 {user.access}
                      </span>
                    )}
                  </div>
                </div>
                <div className="actions">
                  <button onClick={() => act(api.undo)} disabled={!view?.can_undo || busy}>
                    Undo
                  </button>
                  <button onClick={() => act(api.reset)} disabled={busy} title="Back to the dashboard their first request built">
                    Reset
                  </button>
                </div>
              </div>
              {kpis.length > 0 && <div className="kpis">{kpis.map(card)}</div>}
              {charts.length > 0 && <div className="charts">{charts.map(card)}</div>}
              {tables.map(card)}
            </>
          ) : (
            !error && <p className="muted">Loading…</p>
          )}
        </main>
        <aside>
          <ChatPanel
            messages={chats[userId] ?? []}
            suggestions={suggestions}
            busy={busy}
            offline={health?.llm === "fake"}
            onSend={send}
          />
          {inspected ? (
            <QueryInspector item={inspected} onClose={() => setInspect(null)} />
          ) : (
            <p className="muted small hint">
              Press <code>{"</>"} query</code> on any widget to see the semantic query it is bound to and the SQL
              the semantic layer wrote for {user?.name.split(" ")[0] ?? "this user"}.
            </p>
          )}
        </aside>
      </div>
    </div>
  );
}
