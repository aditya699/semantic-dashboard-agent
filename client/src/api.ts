import type { AgentReply, DashboardView, Health, User } from "./types";

const BASE = import.meta.env.VITE_API_URL ?? "http://localhost:8010";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => call<Health>("/api/health"),
  users: () => call<User[]>("/api/users"),
  dashboard: (user: string) => call<DashboardView>(`/api/users/${user}/dashboard`),
  suggestions: (user: string) => call<string[]>(`/api/users/${user}/suggestions`),
  chat: (user: string, message: string) =>
    call<{ reply: AgentReply; view: DashboardView }>(`/api/users/${user}/chat`, {
      method: "POST",
      body: JSON.stringify({ message }),
    }),
  undo: (user: string) => call<DashboardView>(`/api/users/${user}/undo`, { method: "POST" }),
  reset: (user: string) => call<DashboardView>(`/api/users/${user}/reset`, { method: "POST" }),
};
