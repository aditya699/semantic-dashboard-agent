// Shapes returned by the FastAPI server (server/app/main.py).

export type Row = Record<string, string | number | null>;

export interface User {
  id: string;
  name: string;
  role: string;
  focus: string;
  access: string;
  first_request: string;
}

export interface Filter {
  dimension: string;
  op: "in" | "not_in";
  values: string[];
}

export interface TimeRange {
  preset?: string | null;
  start?: string | null;
  end?: string | null;
}

export interface SemanticQuery {
  metrics: string[];
  dimensions: string[];
  filters: Filter[];
  grain: string | null;
  time_range: TimeRange | null;
  compare: string | null;
  order_by: { field: string; direction: string }[];
  limit: number | null;
}

export type WidgetType = "kpi" | "line" | "bar" | "table";

export interface Widget {
  id: string;
  type: WidgetType;
  title: string;
  query: SemanticQuery;
  note: string | null;
}

export interface Dashboard {
  title: string;
  description: string;
  filters: Filter[];
  time_range: TimeRange | null;
  widgets: Widget[];
}

export interface QueryResult {
  columns: string[];
  rows: Row[];
  row_count: number;
  time_range: { start: string; end: string };
  previous_range: { start: string; end: string } | null;
  notes: string[];
  sql: string;
  ms: number;
}

export interface RenderedWidget {
  widget: Widget;
  query: SemanticQuery; // the widget's query with dashboard filters and range merged in
  data?: QueryResult;
  error?: string;
}

export type MetricFormat = "inr" | "number" | "percent";

export interface DashboardView {
  user: string;
  dashboard: Dashboard | null;
  widgets: RenderedWidget[];
  formats: Record<string, { label: string; format: MetricFormat }>;
  history: { at: string; request: string; changes: string[] }[];
  updated_at?: string;
  can_undo?: boolean;
}

export interface Step {
  name: string;
  input: Record<string, unknown>;
  ok: boolean;
  summary: string;
}

export interface AgentReply {
  reply: string;
  steps: Step[];
  dashboard_changed: boolean;
  provider: string;
}

export interface Health {
  ok: boolean;
  llm: "fake" | "anthropic";
  model: string;
  data: { start: string; end: string };
}
