export const API = process.env.NEXT_PUBLIC_API ?? "http://localhost:8000";

export type Proposal = { id: string; title: string; team: string; kind: string; date: string; text: string; predicted_weeks: number; confidence: number };
export type Precedent = { decision_id: string; what_happened: string; why_it_matters: string };
export type RiskPhrase = { phrase: string; decision_id: string; why: string };
export type Forecast = { not_a_plan?: boolean; risk_phrases?: RiskPhrase[]; expected_weeks: number; p_on_time: number; verdict: string; headline: string; precedents: Precedent[]; likely_failed_assumptions: string[]; required_changes: string[]; via?: string; model_weeks?: number; slip_basis?: { ratios: Record<string, number>; median: number; grounded_weeks: number; on_time?: number; n?: number; p_history?: number }; model_p_on_time?: number; incident_basis?: Record<string, string>; verdict_from_history?: boolean; incidents_on_time?: boolean; note_adjustment?: { weeks: number; reason: string; notes: string[]; away_from?: string; away_to?: string; project_start?: string; project_end?: string; overlap_days?: number; backup_named?: boolean }; before_note?: { expected_weeks: number; p_on_time: number }; reference_class?: { conditions: Record<string, boolean | null>; kind: string | null; decisions: { id: string; ratio: number }[]; median: number; on_time: number; n: number; model_weeks: number; model_p_on_time: number; incidents?: string[] } };
export type Memory = { id: string; text: string; type: string; date: string | null; decision_ids: string[] };
/** Set by the backend safety net: "saved" means the live call failed and a rehearsal answer was served. */
export type Sourced = { source?: "live" | "saved"; saved_at?: string; fallback_reason?: string };
export type Advice = Sourced & { proposal: Proposal; without_memory: Forecast; with_memory: Forecast; evidence: Memory[] };
export type OutcomeEvent = { type: "outcome"; id: string; n: number; actual_weeks: number; team_weeks: number; on_weeks: number; off_weeks: number; running: { on: number; off: number; team: number } };
export type Summary = { n: number; window: number; mae_first: Record<string, number>; mae_last: Record<string, number>; brier_on: number; brier_off: number };

// Saved answers come back at once. Live answers can take minutes under the free-plan Groq token limit, so the
// limit matches the backend live timeout (300 s) and only catches a hung backend.
const TIMEOUT_MS = 300_000;

async function call(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API}${path}`, { ...init, signal: AbortSignal.timeout(TIMEOUT_MS) });
  } catch (e) {
    if ((e as Error).name === "TimeoutError") throw new Error("The backend did not answer in 5 minutes.");
    throw new Error(`Backend not reachable at ${API}.`);
  }
}

export async function get<T>(path: string): Promise<T> {
  const r = await call(path);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? `${r.status}`);
  return r.json();
}
export async function post<T>(path: string, body?: unknown): Promise<T> {
  const r = await call(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? `${r.status}`);
  return r.json();
}
export type Premortem = Sourced & { dated: string; text: string };
export type Improved = Sourced & { proposal: Proposal; with_memory: Forecast; changes: string[] };

// ---- Team history (real SiP company, CSV uploads) ----
export type HistoryTarget = { id: string; title: string; work_type: string; person: string; estimate: number; estimated_on: string };
export type BacktestScores = { mae_hours: number; median_pct_error: number; within_25pct: number; mean_abs_log_error: number };
export type Backtest = { tasks: number; estimate: BacktestScores; memory: BacktestScores; brier: { estimate_says_on_time: number; company_rate: number; memory: number }; memory_better_tasks: number; memory_worse_tasks: number };
export type HistoryItem = { id: string; name: string; kind: "real" | "upload"; bank: string; tasks_in_source: number; selected_for_memory: number; stored: number | null; as_of: string; people: string[]; targets: HistoryTarget[]; examples?: string[]; backtest?: Backtest; attribution?: string; report?: ImportReport };
export type ImportReport = { tasks: number; skipped: Record<string, number>; unit: string; used_row_order: boolean; columns: Record<string, string>; first: string; last: string; own_test?: OwnTest };
export type OwnTest = { tasks: number; scored: number; skipped: number; estimate_mae_hours?: number; memory_mae_hours?: number; change_pct?: number | null; memory_closer?: number; estimate_closer?: number; within_25pct?: { estimate: number; memory: number } };
export type ClassTask = { id: string; estimate: number; actual: number; ratio: number; done: string; person: string };
export type HistoryForecast = Sourced & { estimate: number; person: string; size: string; estimated_on: string; memory_tasks_before: number; tier: string[]; class: ClassTask[]; evidence: { text: string; date: string | null; document_id: string | null }[]; expected: number; range?: [number, number]; p_on_time: number | null; median_ratio: number | null; on_time?: number; n?: number; note: string; actual?: number; memory_error?: number; estimate_error?: number; task: HistoryTarget | null; history: string; memory_complete?: boolean; memory_tasks_total?: number; strength?: Strength };
export type Curve = { summary: Backtest; points: { n: number; date: string; estimate: number; memory: number }[]; attribution: string; frozen_in_commit: string; range_coverage?: Record<"design" | "test", { tasks: number; inside: number; pct: number | null }>; strength_check?: Record<"design" | "test", Partial<Record<Strength, { tasks: number; mae_hours: number; within_25pct: number }>>> };
export type Strength = "strong" | "medium" | "weak" | "none";
export type LoadStatus = { job: { state: string; total?: number; queued?: number; skipped_existing?: number; error?: string | null }; stored: number | null; pending: number | null };
export type Recalled = Sourced & { query: string; person: string | null; memories: { text: string; date: string | null; document_id: string | null; tags: string[] }[] };
