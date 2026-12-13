import { useState } from "react";
import type { Step } from "../types";

export interface ChatMessage {
  role: "user" | "agent";
  text: string;
  steps?: Step[];
}

interface Props {
  messages: ChatMessage[];
  suggestions: string[];
  busy: boolean;
  offline: boolean;
  onSend: (text: string) => void;
}

export function ChatPanel({ messages, suggestions, busy, offline, onSend }: Props) {
  const [text, setText] = useState("");
  const send = (value: string) => {
    if (!value.trim() || busy) return;
    onSend(value.trim());
    setText("");
  };
  return (
    <section className="card chat">
      <h2>Ask your agent</h2>
      <div className="messages">
        {messages.length === 0 && (
          <p className="muted">
            Ask for a change in plain language. The agent can only use the governed metrics, and
            only sees the rows you are allowed to see.
          </p>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>
            <div className="bubble">{m.text}</div>
            {m.steps && m.steps.length > 0 && (
              <ul className="steps">
                {m.steps.map((s, j) => (
                  <li key={j} className={s.ok ? "ok" : "err"} title={JSON.stringify(s.input, null, 1)}>
                    <code>{s.name}</code> {s.ok ? "✓" : "✗"} <span>{s.summary}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
        {busy && <div className="msg agent"><div className="bubble muted">Working…</div></div>}
      </div>
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          send(text);
        }}
      >
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="e.g. make it weekly"
          disabled={busy}
        />
        <button type="submit" disabled={busy || !text.trim()}>
          Send
        </button>
      </form>
      <div className="chips">
        <span className="muted small">{offline ? "Scripted prompts (offline mode):" : "Try:"}</span>
        {suggestions.map((s) => (
          <button key={s} className="chip" onClick={() => send(s)} disabled={busy}>
            {s}
          </button>
        ))}
      </div>
    </section>
  );
}
