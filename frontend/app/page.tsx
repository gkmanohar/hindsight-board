"use client";

import { useEffect, useMemo, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import WeeksBar from "@/components/WeeksBar";
import Highlighted from "@/components/Highlighted";
import RealHistory from "@/components/RealHistory";
import StageCheck from "@/components/StageCheck";
import { useScrollIntoView } from "@/lib/useScrollIntoView";
import { API, Advice, Forecast, Improved, OutcomeEvent, Premortem, Proposal, Sourced, Summary, get, post } from "@/lib/api";

const BLANK: Proposal = { id: "custom", title: "Write your own", team: "Platform", kind: "migration", date: new Date().toISOString().slice(0, 10), text: "", predicted_weeks: 6, confidence: 80 };

const VERDICT: Record<string, string> = { go: "Go", go_with_changes: "Go, with changes", stop: "Stop" };

/** "2027-01-05" -> "Jan 5" (a date that cannot be read stays as written). */
function shortDate(iso?: string) {
  const d = iso ? new Date(`${iso}T00:00:00Z`) : null;
  return d && !isNaN(d.getTime()) ? d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" }) : iso ?? "";
}

// Same rule as band/board_agents.py kind_of: the first verb sets the kind of work (27 of 28 past decision
// titles read right), other words are the fallback. The kind decides which past decisions a forecast uses.
const VERBS: Record<string, string> = { build: "build", create: "build", develop: "build", write: "build",
  buy: "buy", purchase: "buy", license: "buy", subscribe: "buy", outsource: "buy",
  migrate: "migration", move: "migration", rewrite: "migration", replace: "migration", port: "migration",
  upgrade: "migration", extract: "migration", adopt: "migration", split: "migration",
  launch: "launch", ship: "launch", release: "launch", roll: "launch", introduce: "launch",
  hire: "hiring", recruit: "hiring", start: "process" };
const KIND_WORDS: [string, RegExp][] = [["buy", /\b(buy|purchase|vendor|licen[cs]e|subscription)\b/], ["build", /\b(build|in-house|our own)\b/],
  ["migration", /\b(migrat\w*|move|rewrite|replace)\b/], ["launch", /\b(launch\w*|ship|release)\b/]];
function kindOf(text: string): string | null {
  const t = text.trim().toLowerCase().replace(/^\W*(we (will|want to|plan to|should)|let's|lets|plan to|proposal:)\s+/, "");
  const first = t.match(/^[a-z]+/)?.[0];
  if (first && VERBS[first]) return VERBS[first];
  return KIND_WORDS.find(([, rx]) => rx.test(t))?.[0] ?? null;
}
function weeksIn(text: string): number | null {
  const m = text.match(/(\d+(?:\.\d+)?)\s*weeks?/i);
  return m ? Number(m[1]) : null;
}

function Panel({ title, tone, f, estimate, max, children }: { title: string; tone: string; f: Forecast; estimate: number; max: number; children?: React.ReactNode }) {
  return (
    <section className="rounded-lg bg-[var(--panel)] p-5 border border-[var(--line)]" style={{ borderTop: `4px solid ${tone}` }}>
      <h3 className="text-lg font-semibold" style={{ color: tone }}>{title}</h3>
      {f.not_a_plan
        ? <p role="status" className="mt-2 rounded border border-[var(--slip)] bg-white p-3 text-base text-[var(--slip)]">{f.headline}</p>
        : <p className="mt-2 text-xl leading-snug display">{f.headline}</p>}
      <div className={`mt-3 flex items-baseline gap-4 ${f.not_a_plan ? "opacity-50" : ""}`}>
        <span className="display text-5xl font-bold">{f.expected_weeks}<span className="text-lg font-medium text-[var(--muted)]"> weeks</span></span>
        <span className="text-sm text-[var(--muted)]">{f.p_on_time}% chance of landing within plan · {VERDICT[f.verdict]}</span>
      </div>
      <WeeksBar estimate={estimate} forecast={f.expected_weeks} color={tone} max={max} />
      {f.reference_class && (() => {
        const rc = f.reference_class;
        const LABEL: Record<string, [string, string]> = { named_owner: ["one named owner", "no single named owner"], spike: ["a spike first", "no spike"], key_person_risk: ["key-person risk", "no key-person risk"] };
        const conds = Object.entries(rc.conditions).filter(([, v]) => v !== null).map(([c, v]) => LABEL[c]?.[v ? 0 : 1] ?? c);
        return (
          <div className="mt-2 text-xs text-[var(--muted)]">
            <p>
              <b className="text-[var(--ink)]">Reference class:</b> past {rc.kind ? `${rc.kind} ` : ""}decisions with {conds.join(", ")}:{" "}
              {rc.decisions.map((d) => `${d.id} ${d.ratio}x`).join(", ")}.
            </p>
            <p className="mt-1">
              Median slip {rc.median}x, so {estimate} × {rc.median} = {Math.round(estimate * rc.median * 10) / 10} weeks.
              On time: {rc.on_time} of {rc.n}, so ({rc.on_time} + 1) ÷ ({rc.n} + 2) = {Math.round(1000 * (rc.on_time + 1) / (rc.n + 2)) / 10}%.
              The model alone said {rc.model_weeks} weeks and {rc.model_p_on_time}%.
            </p>
            {rc.incidents && rc.incidents.length > 0 && (
              <p className="mt-1">
                <b className="text-[var(--slip)]">{rc.incidents.length} of {rc.n} of these caused incidents</b> ({rc.incidents.join(", ")}).
              </p>
            )}
          </div>
        );
      })()}
      {f.model_weeks !== undefined && f.slip_basis && (
        <p className="mt-2 text-xs text-[var(--muted)]">
          The model first said {f.model_weeks} weeks. Remembered slip ratios{" "}
          {Object.entries(f.slip_basis.ratios).map(([id, r]) => `${id} ${r}x`).join(", ")} give a median of {f.slip_basis.median}x,
          so {estimate} × {f.slip_basis.median} = {f.slip_basis.grounded_weeks} weeks.
        </p>
      )}
      {f.model_p_on_time !== undefined && f.slip_basis?.n !== undefined && (
        <p className="mt-1 text-xs text-[var(--muted)]">
          On-time chance: {f.slip_basis.on_time} of {f.slip_basis.n} similar past decisions landed within plan,
          so ({f.slip_basis.on_time} + 1) ÷ ({f.slip_basis.n} + 2) = {f.slip_basis.p_history}%. The model had said {f.model_p_on_time}%.
        </p>
      )}
      {f.note_adjustment && f.note_adjustment.weeks > 0 && (
        <p className="mt-2 rounded bg-[var(--paper)] px-2 py-1 text-xs">
          <b>+{f.note_adjustment.weeks} weeks from a note you taught</b>{f.before_note ? ` (was ${f.before_note.expected_weeks} weeks, ${f.before_note.p_on_time}% on time)` : ""}: {f.note_adjustment.reason}
          {f.note_adjustment.overlap_days !== undefined && f.note_adjustment.away_from && f.note_adjustment.project_end && (
            <span className="mt-1 block text-[var(--muted)]">
              Away {shortDate(f.note_adjustment.away_from)} to {shortDate(f.note_adjustment.away_to)}, inside the project ({shortDate(f.note_adjustment.project_start)} to {shortDate(f.note_adjustment.project_end)}):
              {" "}{f.note_adjustment.overlap_days} days ÷ 7 = {(f.note_adjustment.overlap_days / 7).toFixed(1)} weeks{f.note_adjustment.backup_named ? ", and a backup is named, so a quarter of that" : ""}.
              {f.before_note ? ` On-time chance: ${f.before_note.p_on_time}% × ${f.before_note.expected_weeks} ÷ ${f.expected_weeks} = ${f.p_on_time}%.` : ""}
            </span>
          )}
        </p>
      )}
      {f.incident_basis && Object.keys(f.incident_basis).length > 0 && (
        <div className="mt-2 text-xs text-[var(--muted)]">
          <b className="text-[var(--slip)]">{f.incidents_on_time === false ? "Past decisions like this caused incidents." : "On time is not the same as safe."}</b>{f.verdict_from_history ? " The board changed its verdict from Go:" : ""}
          <ul className="mt-1 list-disc pl-4">
            {Object.entries(f.incident_basis).map(([id, t]) => <li key={id}><b>{id}</b>: {t}</li>)}
          </ul>
        </div>
      )}
      {children}
    </section>
  );
}

/** Small, honest label when the backend served a rehearsal answer instead of a live one. */
function SavedTag({ r }: { r: Sourced | null | undefined }) {
  if (r?.source !== "saved") return null;
  const day = r.saved_at ? new Date(r.saved_at).toLocaleDateString(undefined, { month: "short", day: "numeric" }) : "";
  const why = r.fallback_reason === "offline mode" ? "Offline mode: no network calls." : "The live call did not answer in time.";
  return <p className="mt-2 text-xs text-[var(--muted)]" title={r.fallback_reason}>Saved answer from the live rehearsal{day && ` (${day})`}. {why}</p>;
}

// If the live replay sends nothing for this long, the saved run takes over.
const REPLAY_STALL_MS = 45_000;

/** **bold** and *italic* inside one line of pattern text. */
function inline(text: string) {
  return text.split(/(\*\*[^*]+\*\*|\*[^*]+\*)/g).map((part, i) =>
    part.startsWith("**") ? <b key={i}>{part.slice(2, -2)}</b>
      : part.startsWith("*") && part.length > 2 ? <i key={i} className="text-[var(--muted)]">{part.slice(1, -1)}</i>
      : part);
}

export default function Home() {
  const [health, setHealth] = useState<Record<string, string | number> | null>(null);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [sel, setSel] = useState<Proposal | null>(null);
  const [advice, setAdvice] = useState<Advice | null>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const [curve, setCurve] = useState<{ n: number; Board: number; "No memory": number; "Team estimate": number }[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [patterns, setPatterns] = useState<{ content: string } & Sourced | null>(null);
  const [replayNote, setReplayNote] = useState("");
  const [pm, setPm] = useState<Premortem | null>(null);
  const [better, setBetter] = useState<Improved | null>(null);
  // Each answer scrolls itself on screen when it arrives (projector, large text).
  const adviceRef = useScrollIntoView<HTMLDivElement>(advice);
  const pmRef = useScrollIntoView<HTMLElement>(pm);
  const betterRef = useScrollIntoView<HTMLElement>(better);
  const [custom, setCustom] = useState<Proposal>(BLANK);
  const [picked, setPicked] = useState({ kind: false, weeks: false }); // a value chosen by hand is never overwritten from the words
  // Projector mode: every size is in rem, so a bigger root font scales the whole page. Remembered per browser.
  const [large, setLarge] = useState(false);
  useEffect(() => {
    const on = localStorage.getItem("hb-large") === "1";
    setLarge(on);
    document.documentElement.style.fontSize = on ? "125%" : "";
  }, []);
  const toggleLarge = () => {
    const on = !large;
    setLarge(on);
    localStorage.setItem("hb-large", on ? "1" : "0");
    document.documentElement.style.fontSize = on ? "125%" : "";
  };

  useEffect(() => {
    get<Record<string, string | number>>("/api/health").then(setHealth).catch((e) => setErr(`Backend not reachable at ${API}: ${e.message}`));
    get<Proposal[]>("/api/proposals").then((p) => { setProposals(p); setSel(p[0]); }).catch(() => {});
  }, []);

  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(label); setErr("");
    try { await fn(); } catch (e) { setErr((e as Error).message); } finally { setBusy(""); }
  };

  const current = sel?.id === "custom" ? custom : sel;
  const ask = (p: Proposal | null = current) => run("ask", async () => { if (p) { setPm(null); setBetter(null); setAdvice(await post<Advice>("/api/advise", p)); } });
  const writePremortem = () => run("pm", async () => { if (advice) setPm(await post<Premortem>("/api/premortem", { proposal: advice.proposal, with_memory: advice.with_memory })); });
  const rewrite = () => run("fix", async () => { if (advice) setBetter(await post<Improved>("/api/improve", { proposal: advice.proposal, with_memory: advice.with_memory })); });
  const [seedNote, setSeedNote] = useState("");
  const seed = () => run("seed", async () => {
    const r = await post<{ retained_documents: number; already_stored?: number; pending?: number | null }>("/api/seed");
    setSeedNote(r.retained_documents === 0 && r.already_stored
      ? `All ${r.already_stored} memories are already loaded. Nothing changed.`
      : r.pending ? `Queued ${r.retained_documents} memories. Hindsight is still reading ${r.pending} of them.` : `Loaded ${r.retained_documents} memories.`);
  });
  // After teaching, keep the forecast on screen and apply only what the note changes.
  const teach = () => run("teach", async () => {
    await post("/api/teach", { text: note }); setNote("");
    if (!advice) { await ask(); return; }
    const r = await post<Advice>("/api/reconsider", { proposal: advice.proposal, with_memory: advice.with_memory });
    setPm(null); setBetter(null);
    setAdvice({ ...advice, with_memory: r.with_memory, evidence: r.evidence, source: r.source, saved_at: r.saved_at });
  });
  const loadPatterns = () => run("patterns", async () => setPatterns(await get<{ content: string } & Sourced>("/api/patterns?refresh=true")));

  const addPoint = (ev: OutcomeEvent) => setCurve((c) => [...c, { n: ev.n, Board: ev.running.on, "No memory": ev.running.off, "Team estimate": ev.running.team }]);

  const playSaved = async () => {
    setCurve([]); setSummary(null);
    const events: (OutcomeEvent & { summary?: Summary })[] = await get("/api/replay/cached");
    for (const ev of events) {
      if (ev.type === "outcome") addPoint(ev);
      if ((ev as { type: string }).type === "done") setSummary(ev.summary ?? null);
      await new Promise((r) => setTimeout(r, 120));
    }
  };

  const playLive = () => new Promise<void>((resolve, reject) => {
    const es = new EventSource(`${API}/api/replay`);
    let timer = setTimeout(() => fail("the live replay stalled"), REPLAY_STALL_MS);
    const fail = (why: string) => { clearTimeout(timer); es.close(); reject(new Error(why)); };
    es.onmessage = (m) => {
      clearTimeout(timer);
      timer = setTimeout(() => fail("the live replay stalled"), REPLAY_STALL_MS);
      const ev = JSON.parse(m.data);
      if (ev.type === "outcome") addPoint(ev);
      if (ev.type === "done") { clearTimeout(timer); setSummary(ev.summary); es.close(); resolve(); }
      if (ev.type === "error") fail(ev.message);
    };
    es.onerror = () => fail("the replay stream closed");
  });

  const startReplay = (cached: boolean) => run("replay", async () => {
    setReplayNote("");
    if (cached) return playSaved();
    setCurve([]); setSummary(null);
    try {
      await playLive();
    } catch (e) {
      // Live failed partway: show the saved run instead of an error, and say so.
      setReplayNote((e as Error).message);
      await playSaved();
    }
  });

  const max = useMemo(() => advice ? Math.max(advice.proposal.predicted_weeks, advice.with_memory.expected_weeks, advice.without_memory.expected_weeks) * 1.15 : 10, [advice]);
  const cited = new Set(advice?.with_memory.precedents.map((p) => p.decision_id) ?? []);

  return (
    <main className="mx-auto max-w-6xl px-5 py-10">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-5xl font-bold">Hindsight Board</h1>
          <p className="mt-2 max-w-xl text-lg text-[var(--muted)]">It read every decision Halcyon Pay made, and how each one turned out. Ask it about the next one.</p>
        </div>
        <div className="text-sm text-[var(--muted)] text-right">
          {health ? <>Memory: <b>{String(health.memory_store)}</b> · Model: <b>{String(health.llm)}</b>{health.demo_mode === "saved" && <> · <b>Offline mode</b></>}</> : "Connecting…"}
          <div><button onClick={seed} disabled={!!busy} className="mt-2 rounded bg-[var(--ink)] px-3 py-1.5 text-white disabled:opacity-50">{busy === "seed" ? "Loading 28 decisions…" : "Load company history"}</button></div>
          {seedNote && <div className="mt-1 text-xs">{seedNote}</div>}
          <StageCheck />
        </div>
      </header>
      <nav aria-label="Sections" className="sticky top-0 z-10 -mx-5 mt-6 flex gap-1 overflow-x-auto border-b border-[var(--line)] bg-[var(--paper)]/95 px-5 py-2 text-sm backdrop-blur">
        {[["judge", "Judge a proposal"], ["learn", "Does it learn?"], ["real", "Real company"], ["patterns", "Patterns"]].map(([id, label]) => (
          <a key={id} href={`#${id}`} className="whitespace-nowrap rounded px-3 py-1 font-medium hover:bg-white">{label}</a>
        ))}
        <button onClick={toggleLarge} aria-pressed={large} className="ml-auto whitespace-nowrap rounded px-3 py-1 font-medium hover:bg-white" title="Bigger text for a projector">
          {large ? "Normal text" : "Large text"}
        </button>
      </nav>
      {err && <p role="alert" className="mt-4 rounded border border-[var(--slip)] bg-white p-3 text-[var(--slip)]">{err}</p>}

      <h2 id="judge" className="mt-12 scroll-mt-16 text-3xl font-semibold">Judge a proposal</h2>
      <div className="mt-4 flex flex-wrap gap-2">
        {[...proposals, BLANK].map((p) => (
          <button key={p.id} onClick={() => { setSel(p); setAdvice(null); setPm(null); setBetter(null); }} aria-pressed={sel?.id === p.id}
            disabled={!!busy} title={busy ? "Wait for the current answer" : undefined}
            className={`rounded border px-3 py-2 text-left text-sm disabled:cursor-wait disabled:opacity-60 ${sel?.id === p.id ? "border-[var(--ink)] bg-[var(--ink)] text-white" : "border-[var(--line)] bg-white"}`}>{p.title}</button>
        ))}
      </div>
      {sel && (
        <div className="mt-4 rounded-lg border border-[var(--line)] bg-white p-5">
          {sel.id === "custom" ? (
            <div className="grid gap-3">
              <label className="text-sm font-medium">Your proposal, as you would write it in Slack or a design doc
                <textarea value={custom.text} onChange={(e) => { const text = e.target.value; setCustom({ ...custom, text, title: text.slice(0, 60) || "Custom proposal",
                  kind: picked.kind ? custom.kind : kindOf(text) ?? custom.kind, predicted_weeks: picked.weeks ? custom.predicted_weeks : weeksIn(text) ?? custom.predicted_weeks }); }} rows={4} maxLength={4000}
                  className="mt-1 w-full rounded border border-[var(--line)] p-2 font-normal" placeholder="Example: Rewrite the payouts service in Rust. The Payments team will own it. 7 weeks. No spike needed." /></label>
              <div className="flex flex-wrap gap-4 text-sm">
                <label>Team <input value={custom.team} onChange={(e) => setCustom({ ...custom, team: e.target.value })} className="ml-1 w-28 rounded border border-[var(--line)] p-1" /></label>
                <label>Type <select value={custom.kind} onChange={(e) => { setPicked({ ...picked, kind: true }); setCustom({ ...custom, kind: e.target.value }); }} className="ml-1 rounded border border-[var(--line)] p-1">
                  {["migration", "build", "buy", "launch", "hiring", "process"].map((k) => <option key={k}>{k}</option>)}</select></label>
                {!picked.kind && kindOf(custom.text) && <span className="self-center text-xs text-[var(--muted)]">Type and estimate read from your words; change them if wrong.</span>}
                <label>Estimate (weeks) <input type="number" min={0.5} max={104} step={0.5} value={custom.predicted_weeks} onChange={(e) => { setPicked({ ...picked, weeks: true }); setCustom({ ...custom, predicted_weeks: Number(e.target.value) }); }} className="ml-1 w-16 rounded border border-[var(--line)] p-1" /></label>
              </div>
            </div>
          ) : (
            <>
              <p className="max-w-3xl text-lg leading-relaxed">{advice && advice.proposal.id === sel.id ? <Highlighted text={sel.text} phrases={advice.with_memory.risk_phrases ?? []} /> : sel.text}</p>
              <p className="mt-2 text-sm text-[var(--muted)]">Team estimate: {sel.predicted_weeks} weeks, {sel.confidence}% confident.
                {advice && (advice.with_memory.risk_phrases?.length ?? 0) > 0 && " Wavy underline: words that repeat a past failure. Hover or tab to see which one."}</p>
            </>
          )}
          <button onClick={() => ask()} disabled={!!busy || (sel.id === "custom" && custom.text.trim().length < 20)} className="mt-4 rounded bg-[var(--memory)] px-4 py-2 font-medium text-white disabled:opacity-50">{busy === "ask" ? "Reading history…" : "Ask the board"}</button>
          {sel.id === "custom" && custom.text.trim().length < 20 && <p className="mt-1 text-xs text-[var(--muted)]">Write a sentence or two first: what you will do, who owns it, and how many weeks.</p>}
        </div>
      )}

      {advice && (
        <>
          <SavedTag r={advice} />
          <div ref={adviceRef} className="mt-6 grid scroll-mt-20 gap-5 md:grid-cols-2">
            <Panel title="Without memory" tone="var(--estimate)" f={advice.without_memory} estimate={advice.proposal.predicted_weeks} max={max} />
            <Panel title="With Hindsight memory" tone="var(--slip)" f={advice.with_memory} estimate={advice.proposal.predicted_weeks} max={max}>
              {advice.with_memory.required_changes.length > 0 && (
                <div className="mt-4"><h4 className="font-semibold">Change before you start</h4>
                  <ul className="mt-1 list-disc pl-5 text-sm leading-relaxed">{advice.with_memory.required_changes.map((c) => <li key={c}>{c}</li>)}</ul></div>)}
              {advice.with_memory.precedents.length > 0 && (
                <div className="mt-4"><h4 className="font-semibold">What happened last time</h4>
                  <ul className="mt-1 space-y-2 text-sm leading-relaxed">{advice.with_memory.precedents.map((p) => (
                    <li key={p.decision_id}><b className="rounded bg-[var(--paper)] px-1.5 py-0.5">{p.decision_id}</b> {p.what_happened} <span className="text-[var(--muted)]">{p.why_it_matters}</span></li>))}</ul></div>)}
              <div className="mt-5 flex flex-wrap gap-2">
                <button onClick={writePremortem} disabled={!!busy} className="rounded border border-[var(--slip)] px-3 py-1.5 text-[var(--slip)] disabled:opacity-50">{busy === "pm" ? "Writing…" : "Write the post-mortem now"}</button>
                <button onClick={rewrite} disabled={!!busy} className="rounded bg-[var(--memory)] px-3 py-1.5 text-white disabled:opacity-50">{busy === "fix" ? "Rewriting…" : "Rewrite it the way that works"}</button>
              </div>
            </Panel>
          </div>

          {pm && (
            <article ref={pmRef} className="mt-5 scroll-mt-20 rounded-lg border border-[var(--line)] bg-white p-6" aria-label="Pre-mortem">
              <p className="text-sm text-[var(--muted)]">Post-mortem dated {pm.dated}, written before the project starts</p>
              <h3 className="mt-1 text-2xl font-semibold">{advice.proposal.title}: what went wrong</h3>
              <div className="mt-3 max-w-3xl whitespace-pre-wrap leading-relaxed">{pm.text}</div>
              <SavedTag r={pm} />
            </article>
          )}
          {better && (
            <section ref={betterRef} className="mt-5 scroll-mt-20 rounded-lg border-2 border-[var(--memory)] bg-white p-6">
              <h3 className="text-2xl font-semibold">The same goal, planned the way that worked before</h3>
              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                {[["Original plan", advice.proposal.predicted_weeks, advice.with_memory, "var(--slip)"], ["Rewritten plan", better.proposal.predicted_weeks, better.with_memory, "var(--memory)"]].map(([label, promised, f, tone]) => {
                  const fc = f as Forecast;
                  return (
                    <div key={label as string} className="rounded border border-[var(--line)] p-4">
                      <p className="font-semibold" style={{ color: tone as string }}>{label as string}</p>
                      <p className="display mt-1 text-3xl font-bold">{fc.p_on_time}%<span className="text-base font-medium text-[var(--muted)]"> chance of landing within plan</span></p>
                      <p className="mt-1 text-sm text-[var(--muted)]">Promises {promised as number} weeks. The board expects {fc.expected_weeks}.</p>
                    </div>
                  );
                })}
              </div>
              <ul className="mt-4 list-disc pl-5 leading-relaxed">{better.changes.map((c) => <li key={c}>{c}</li>)}</ul>
              <p className="mt-4 max-w-3xl rounded bg-[var(--paper)] p-3 leading-relaxed">{better.proposal.text}</p>
              <p className="mt-2 text-sm text-[var(--muted)]">{better.with_memory.headline}</p>
              <SavedTag r={better} />
            </section>
          )}

          <div className="mt-5 grid gap-5 md:grid-cols-[2fr_1fr]">
            <section className="rounded-lg border border-[var(--line)] bg-white p-5">
              <h3 className="text-lg font-semibold">Memories it recalled ({advice.evidence.length})</h3>
              <ul tabIndex={0} aria-label="Memories it recalled" className="mt-3 max-h-80 space-y-2 overflow-auto text-sm leading-relaxed">
                {advice.evidence.map((m) => (
                  <li key={m.id} className={`rounded border p-2 ${m.decision_ids.some((d) => cited.has(d)) ? "border-[var(--slip)]" : "border-[var(--line)]"}`}>
                    <span className="text-[var(--muted)]">{m.date ?? "undated"} · {m.decision_ids.join(", ") || m.type}</span>
                    <p>{m.text.length > 280 ? `${m.text.slice(0, 280)}…` : m.text}</p>
                  </li>))}
              </ul>
              <p className="mt-2 text-xs text-[var(--muted)]">Red outline: memory the board cited in its answer.</p>
            </section>
            <section className="rounded-lg border border-[var(--line)] bg-white p-5">
              <h3 className="text-lg font-semibold">Teach it something new</h3>
              <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={5} maxLength={1000} className="mt-3 w-full rounded border border-[var(--line)] p-2 text-sm"
                placeholder="Example: Dmitri Volkov will be on parental leave from January 5 to April 1." />
              <button onClick={teach} disabled={!note.trim() || !!busy} className="mt-2 rounded bg-[var(--ink)] px-3 py-1.5 text-white disabled:opacity-50">{busy === "teach" ? "Remembering…" : "Remember and ask again"}</button>
            </section>
          </div>
        </>
      )}

      <h2 id="learn" className="mt-14 scroll-mt-16 text-3xl font-semibold">Does it learn?</h2>
      <p className="mt-2 max-w-2xl text-[var(--muted)]">Replay starts with an empty memory and walks through company history in date order. Before each outcome is known, the board forecasts it. Then the outcome goes into memory. Lower error is better.</p>
      <div className="mt-4 flex gap-2">
        <button onClick={() => startReplay(false)} disabled={!!busy} className="rounded bg-[var(--memory)] px-4 py-2 font-medium text-white disabled:opacity-50">{busy === "replay" ? "Replaying…" : "Replay 28 decisions live"}</button>
        <button onClick={() => startReplay(true)} disabled={!!busy} className="rounded border border-[var(--ink)] px-4 py-2 disabled:opacity-50">Play saved run</button>
      </div>
      <div className="mt-4 h-80 rounded-lg border border-[var(--line)] bg-white p-4">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={curve} margin={{ left: 8, right: 16, top: 8, bottom: 8 }}>
            <CartesianGrid stroke="var(--line)" vertical={false} />
            <XAxis dataKey="n" label={{ value: "Decisions scored so far", position: "insideBottom", offset: -4 }} />
            <YAxis label={{ value: "Miss (weeks)", angle: -90, position: "insideLeft", offset: 10 }} />
            <Tooltip /><Legend verticalAlign="top" />
            <Line dataKey="No memory" stroke="#8a94ab" strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line dataKey="Team estimate" stroke="#14213d" strokeDasharray="5 4" strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line dataKey="Board" name="With Hindsight memory" stroke="#c2255c" strokeWidth={3.5} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      {replayNote && <p className="mt-2 text-xs text-[var(--muted)]" title={replayNote}>Showing the saved run from rehearsal. The live replay did not complete.</p>}
      {summary && (
        <p className="mt-3 max-w-3xl text-lg">Across the last {summary.window} decisions the board missed by <b>{summary.mae_last.on} weeks</b> on average. Without memory it missed by {summary.mae_last.off}. The teams' own estimates missed by {summary.mae_last.team}.</p>
      )}

      <RealHistory />

      <h2 id="patterns" className="mt-14 scroll-mt-16 text-3xl font-semibold">Patterns it found by itself</h2>
      <p className="mt-2 max-w-2xl text-[var(--muted)]">Nobody told the board these. It recalls every past decision from Hindsight, reads its owner, spike, key-person risk, slip ratio and incidents, then groups and counts. No model writes these numbers, so each one traces to the decisions listed with it.</p>
      <button onClick={loadPatterns} disabled={!!busy} className="mt-4 rounded bg-[var(--ink)] px-4 py-2 text-white disabled:opacity-50">{busy === "patterns" ? "Reading memory…" : "Show failure patterns"}</button>
      {patterns && (
        <ul className="mt-4 space-y-2 rounded-lg border border-[var(--line)] bg-white p-5 text-sm leading-relaxed">
          {patterns.content.split("\n").filter((l) => l.trim()).map((l, i) => <li key={i}>{inline(l.replace(/^\s*[-*]\s+/, ""))}</li>)}
        </ul>
      )}
      <SavedTag r={patterns} />
    </main>
  );
}
