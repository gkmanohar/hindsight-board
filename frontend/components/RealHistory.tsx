"use client";

import { useEffect, useState } from "react";
import { useScrollIntoView } from "@/lib/useScrollIntoView";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Curve, HistoryForecast, HistoryItem, HistoryTarget, ImportReport, LoadStatus, OwnTest, Recalled, get, post } from "@/lib/api";

const REPO = "https://github.com/gkmanohar/hindsight-board";

function hours(h: number) {
  return `${Math.round(h * 10) / 10}h`;
}

/** One forecast read from memory, with the arithmetic shown and, for a past task, a reveal of what happened. */
/** Would memory have helped this team? The same method replayed over its own uploaded tasks (backend history.own_backtest). */
function OwnTestResult({ t }: { t: OwnTest }) {
  if (!t.scored || t.estimate_mae_hours === undefined || t.memory_mae_hours === undefined) {
    return <p className="mt-3 text-sm">Not enough history yet to test memory on your own tasks: each task needs 3 earlier finished tasks of its size.</p>;
  }
  const better = t.memory_mae_hours < t.estimate_mae_hours;
  const pct = Math.abs(t.change_pct ?? 0);
  return (
    <div className="mt-3 rounded-lg border border-[var(--line)] bg-white p-3 text-sm">
      <p className="font-semibold">Tested on your own past tasks</p>
      <p className="mt-1">
        Your estimates missed by <b>{t.estimate_mae_hours}h</b> on average. Memory would have missed by{" "}
        <b style={{ color: better ? "var(--memory)" : "var(--slip)" }}>{t.memory_mae_hours}h</b>
        {better ? ` (${pct}% less).` : pct === 0 ? " (the same)." : ` (${pct}% more: on your history, your own estimates did better).`}
      </p>
      <p className="mt-1 text-xs text-[var(--muted)]">
        {t.scored} of your {t.tasks} tasks, each forecast only from tasks finished before it was estimated.
        Memory was closer on {t.memory_closer}, your estimate on {t.estimate_closer}.
        {t.skipped > 0 && ` ${t.skipped} early tasks had too little history and are left out.`}
      </p>
    </div>
  );
}

/** How much to trust a forecast: levels fixed on 2006-2009, checked once on 2010-2014 (backend forecast_math.py). */
function StrengthLine({ f }: { f: HistoryForecast }) {
  if (!f.strength) return null;
  const text: Record<string, [string, string]> = {
    strong: ["Strong evidence", `${f.n} of person ${f.person}'s own past tasks of this size.`],
    medium: ["Medium evidence", `${f.n} past tasks of this size, from everyone: not enough of person ${f.person}'s own.`],
    weak: ["Weak evidence", `only ${f.n} matching past tasks. Treat this as a guess.`],
    none: ["No evidence", "no past tasks of this size yet, so the estimate stands."],
  };
  const [label, detail] = text[f.strength];
  const tone = f.strength === "strong" ? "var(--memory)" : f.strength === "medium" ? "var(--ink)" : "var(--slip)";
  return <p className="mt-2 text-sm"><b style={{ color: tone }}>{label}:</b> {detail}</p>;
}

function ForecastCard({ f, children }: { f: HistoryForecast; children?: React.ReactNode }) {
  const [revealed, setRevealed] = useState(false);
  const card = useScrollIntoView<HTMLElement>(f);  // a new forecast lands below the buttons
  useEffect(() => setRevealed(false), [f]);
  const known = f.actual !== undefined;
  const closer = known && f.memory_error !== undefined && f.estimate_error !== undefined
    ? (f.memory_error < f.estimate_error ? "memory" : f.memory_error > f.estimate_error ? "estimate" : "tie") : null;
  return (
    <section ref={card} className="mt-4 scroll-mt-20 rounded-lg border-2 border-[var(--memory)] bg-white p-5">
      {f.task && <p className="text-sm text-[var(--muted)]">{f.task.id} · {f.task.work_type} · estimated {f.task.estimated_on} by person {f.task.person}</p>}
      {f.task && <p className="mt-1 font-medium">{f.task.title}</p>}
      <div className="mt-3 grid gap-4 sm:grid-cols-3">
        <div>
          <p className="text-xs uppercase tracking-wide text-[var(--muted)]">The estimate</p>
          <p className="display text-4xl font-bold text-[var(--estimate)]">{hours(f.estimate)}</p>
        </div>
        <div>
          <p className="text-xs uppercase tracking-wide text-[var(--memory)]">Hindsight memory says</p>
          <p className="display text-4xl font-bold text-[var(--memory)]">{hours(f.expected)}</p>
          {f.range && <p className="text-sm">likely {hours(f.range[0])} to {hours(f.range[1])}</p>}
          {f.p_on_time !== null && <p className="text-sm text-[var(--muted)]">{f.p_on_time}% chance of landing within 115% of the estimate</p>}
          <StrengthLine f={f} />
        </div>
        <div>
          <p className="text-xs uppercase tracking-wide text-[var(--muted)]">What really happened</p>
          {known ? (revealed
            ? <p className="display text-4xl font-bold">{hours(f.actual!)}</p>
            : <button onClick={() => setRevealed(true)} className="mt-1 rounded bg-[var(--ink)] px-4 py-2 text-sm font-semibold text-white">Reveal what happened</button>)
            : <p className="mt-2 text-sm text-[var(--muted)]">A new task: nobody knows yet.</p>}
        </div>
      </div>
      {known && revealed && (
        <p className="mt-3 rounded bg-[var(--paper)] px-3 py-2 text-sm">
          {closer === "memory" && <><b className="text-[var(--memory)]">Memory was closer</b>: off by {hours(f.memory_error!)}, the estimate by {hours(f.estimate_error!)}.</>}
          {closer === "estimate" && <><b className="text-[var(--slip)]">The estimate was closer</b>: off by {hours(f.estimate_error!)}, memory by {hours(f.memory_error!)}. Memory is right more often than not on large misses, not on every task.</>}
          {closer === "tie" && <>Both were off by {hours(f.estimate_error!)}.</>}
        </p>
      )}
      <div className="mt-3 text-xs text-[var(--muted)]">
        <p>{f.note}</p>
        {f.median_ratio !== null && f.n !== undefined && (
          <p className="mt-1">
            Memory held {f.memory_tasks_before} tasks finished before {f.estimated_on}. The {f.n} most recent {f.tier.includes("person") ? `by person ${f.person} ` : ""}in the {f.size} band
            took a median {f.median_ratio}× their estimate, so {hours(f.estimate)} × {f.median_ratio} = {hours(f.expected)}.
            On time: {f.on_time} of {f.n}, so ({f.on_time} + 1) ÷ ({f.n} + 2) = {f.p_on_time}%.
          </p>
        )}
      </div>
      {f.class.length > 0 && (
        <details className="mt-2 text-xs">
          <summary className="cursor-pointer text-[var(--muted)]">The {f.class.length} past tasks it used (from Hindsight)</summary>
          <div className="mt-2 flex flex-wrap gap-1">
            {f.class.map((c) => (
              <span key={c.id} className="rounded border border-[var(--line)] px-1.5 py-0.5" title={`done ${c.done}`}
                style={{ color: c.ratio > 1.15 ? "var(--slip)" : "var(--ink)" }}>
                {c.id}: {c.estimate}h → {c.actual}h
              </span>
            ))}
          </div>
        </details>
      )}
      {f.evidence.length > 0 && (
        <div className="mt-3 text-xs">
          <p className="font-semibold">What Hindsight recalled</p>
          <ul className="mt-1 list-disc pl-4 text-[var(--muted)]">
            {f.evidence.map((e, i) => <li key={i}>{e.text}</li>)}
          </ul>
        </div>
      )}
      {children}
      {f.memory_complete === false && <p className="mt-2 text-xs text-[var(--slip)]">Hindsight is still reading this history ({f.memory_tasks_total} tasks so far), so this forecast can change.</p>}
      {f.source === "saved" && (
        <p className="mt-2 text-xs text-[var(--muted)]" title={f.fallback_reason}>
          {f.fallback_reason?.startsWith("MemoryStillLoading")
            ? `Saved answer from the live rehearsal, made with complete memory: ${f.fallback_reason.split(": ").slice(1).join(": ")}.`
            : "Saved answer from the live rehearsal. The live call did not answer in time, or the app runs offline."}
        </p>
      )}
    </section>
  );
}

export default function RealHistory() {
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [hid, setHid] = useState("sip");
  const [curve, setCurve] = useState<Curve | null>(null);
  const [fc, setFc] = useState<HistoryForecast | null>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [person, setPerson] = useState("");
  const [est, setEst] = useState(6);
  const [title, setTitle] = useState("");
  const [upName, setUpName] = useState("");
  const [upFile, setUpFile] = useState<File | null>(null);
  const [offlineReport, setOfflineReport] = useState<ImportReport | null>(null);
  const [status, setStatus] = useState<LoadStatus | null>(null);
  const [actual, setActual] = useState(0);
  const [question, setQuestion] = useState("");
  const [recalled, setRecalled] = useState<Recalled | null>(null);
  const recalledRef = useScrollIntoView<HTMLUListElement>(recalled, "nearest");
  const [learn, setLearn] = useState<{ id: string; before: HistoryForecast; after: HistoryForecast | null; waiting: boolean } | null>(null);

  const load = () => get<HistoryItem[]>("/api/history").then(setItems).catch((e) => setErr(e.message));
  useEffect(() => {
    load();
    get<Curve>("/api/history/sip/curve").then(setCurve).catch(() => {});
  }, []);
  const h = items.find((x) => x.id === hid);
  useEffect(() => { setPerson(h?.people[0] ?? ""); setFc(null); }, [hid, h?.people.length]);

  // While a history loads into memory, show progress every few seconds.
  useEffect(() => {
    if (!h || h.kind !== "upload") { setStatus(null); return; }
    let stop = false;
    const tick = async () => {
      try {
        const s = await get<LoadStatus>(`/api/history/${h.id}/status`);
        if (!stop) setStatus(s);
        if (!stop && (s.pending ?? 0) > 0) setTimeout(tick, 4000);
      } catch { /* status is shown when available */ }
    };
    tick();
    return () => { stop = true; };
  }, [h?.id]);

  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label); setErr("");
    try { await fn(); } catch (e) { setErr((e as Error).message); } finally { setBusy(""); }
  }
  const forecastTarget = (t: HistoryTarget) => run(t.id, async () => setFc(await post<HistoryForecast>(`/api/history/${hid}/forecast`, { task_id: t.id })));
  const forecastNew = () => run("new", async () => { setLearn(null); setActual(0); setFc(await post<HistoryForecast>(`/api/history/${hid}/forecast`, { estimate: est, person, title })); });
  // "Record what happened": the real hours go into Hindsight, then the same task is forecast again once memory has them.
  const record = () => run("record", async () => {
    if (!fc || !(actual > 0)) throw new Error("Enter the real hours first.");
    const before = fc;
    const r = await post<{ task: { id: string } }>(`/api/history/${hid}/outcome`, { estimate: est, actual, person, title });
    setLearn({ id: r.task.id, before, after: null, waiting: true });
    for (let i = 0; i < 60; i++) {
      const again = await post<HistoryForecast>(`/api/history/${hid}/forecast`, { estimate: est, person, title });
      if (again.class.some((c) => c.id === r.task.id)) {
        setLearn({ id: r.task.id, before, after: again, waiting: false });
        setFc(again);
        load();
        return;
      }
      await new Promise((ok) => setTimeout(ok, 5000));
    }
    setLearn({ id: r.task.id, before, after: null, waiting: false });
    throw new Error("Hindsight has not stored it after 5 minutes. On a free Groq plan it can wait for a rate limit; try the forecast again later.");
  });
  const ask = (q: string) => run("recall", async () => {
    setQuestion(q);
    setRecalled(await post<Recalled>(`/api/history/${hid}/recall`, { query: q }));
  });
  const upload = () => run("upload", async () => {
    if (!upFile) throw new Error("Choose a CSV file first.");
    if (upFile.size > 5_000_000) throw new Error("The file is over 5 MB. Export fewer rows, for example one year.");
    const text = await upFile.text();
    const r = await post<{ id: string | null; offline?: boolean; report?: ImportReport }>("/api/history/upload", { name: upName || upFile.name.replace(/\.csv$/i, ""), csv: text });
    if (r.offline || !r.id) {
      setOfflineReport(r.report ?? null);
      return;
    }
    setOfflineReport(null);
    await load();
    setHid(r.id);
  });

  const s = curve?.summary;
  return (
    <div>
      <h2 id="real" className="mt-14 scroll-mt-16 text-3xl font-semibold">Real history: does it hold on data it never saw?</h2>
      <p className="mt-2 max-w-3xl text-[var(--muted)]">
        The 28 decisions above are synthetic. This is a real company: {s ? "3,867" : "thousands of"} software tasks from Software in Partnership, 2004 to 2014,
        each with the developer&apos;s estimate and the hours it really took. Every past task is a Hindsight memory. The method was chosen on 2004–2009 and
        frozen in git (<a className="underline" href={`${REPO}/commit/887e0f5`} target="_blank" rel="noreferrer">commit 887e0f5</a>) before its one run on 2010–2014.
      </p>

      {s && (
        <div className="mt-5 grid gap-5 lg:grid-cols-2">
          <section className="rounded-lg border border-[var(--line)] bg-white p-5">
            <h3 className="font-semibold">{s.tasks} tasks it never saw (2010–2014)</h3>
            <table className="mt-3 w-full text-sm">
              <thead><tr className="text-left text-[var(--muted)]"><th className="font-medium"></th><th className="font-medium">Estimate</th><th className="font-medium text-[var(--memory)]">Memory</th></tr></thead>
              <tbody>
                <tr className="border-t border-[var(--line)]"><td className="py-1">Average miss (the measure fixed in advance)</td><td>{hours(s.estimate.mae_hours)}</td><td className="font-semibold text-[var(--memory)]">{hours(s.memory.mae_hours)}</td></tr>
                <tr className="border-t border-[var(--line)]"><td className="py-1">On-time calibration (Brier, lower is better)</td><td>{s.brier.company_rate} <span className="text-xs text-[var(--muted)]">company rate</span></td><td className="font-semibold text-[var(--memory)]">{s.brier.memory}</td></tr>
                <tr className="border-t border-[var(--line)]"><td className="py-1">Tasks within 25% of the real hours</td><td className="font-semibold">{s.estimate.within_25pct}</td><td>{s.memory.within_25pct}</td></tr>
              </tbody>
            </table>
            {curve?.range_coverage && curve.range_coverage.test.pct !== null && (
              <p className="mt-3 text-xs text-[var(--muted)]">
                <b className="text-[var(--ink)]">Likely range</b> (10th to 90th percentile of the past tasks it used): the real hours fell inside it
                for {curve.range_coverage.test.inside} of {curve.range_coverage.test.tasks} test tasks ({curve.range_coverage.test.pct}%), and {curve.range_coverage.design.pct}% of design tasks.
                Added after the method was frozen, so both periods are shown.
              </p>
            )}
            {curve?.strength_check?.test.strong && (
              <p className="mt-3 text-xs text-[var(--muted)]">
                <b className="text-[var(--ink)]">Evidence strength</b> (strong: 20 or more of the person&apos;s own tasks of that size; medium: 20 or more from everyone;
                weak: fewer than 20). Levels set on 2006–2009, then checked on the test tasks: strong forecasts missed by {curve.strength_check.test.strong.mae_hours}h
                on average ({curve.strength_check.test.strong.tasks} tasks)
                {(["medium", "weak"] as const).filter((k) => curve.strength_check?.test[k]).map((k) => `, ${k} by ${curve.strength_check!.test[k]!.mae_hours}h (${curve.strength_check!.test[k]!.tasks} tasks)`).join("")}.
              </p>
            )}
            <p className="mt-3 text-xs text-[var(--muted)]">
              A real but modest win: memory cuts the average miss by {Math.round(100 * (1 - s.memory.mae_hours / s.estimate.mae_hours))}%, mostly on the big misses.
              These developers estimated small tasks well, so memory does not beat them on typical tasks.
            </p>
          </section>
          <section className="rounded-lg border border-[var(--line)] bg-white p-5">
            <h3 className="font-semibold">Average miss so far, in date order</h3>
            <div className="mt-2 h-56">
              <ResponsiveContainer>
                <LineChart data={curve!.points}>
                  <CartesianGrid stroke="#e3e7ee" />
                  <XAxis dataKey="n" tick={{ fontSize: 11 }} label={{ value: "tasks", position: "insideBottomRight", offset: -2, fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} unit="h" width={40} />
                  <Tooltip formatter={(v) => `${v}h`} labelFormatter={(n) => `first ${n} tasks`} />
                  <Legend />
                  <Line dataKey="estimate" name="Developer's estimate" stroke="var(--estimate)" dot={false} strokeWidth={2} />
                  <Line dataKey="memory" name="Hindsight memory" stroke="var(--memory)" dot={false} strokeWidth={3} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </section>
        </div>
      )}

      <div className="mt-6 flex flex-wrap items-center gap-3">
        <label className="text-sm font-medium" htmlFor="history">History</label>
        <select id="history" value={hid} onChange={(e) => setHid(e.target.value)} className="rounded border border-[var(--line)] bg-white px-2 py-1 text-sm">
          {items.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
        </select>
        {h && <span className="text-xs text-[var(--muted)]">{h.stored === null ? "memory not reachable: saved answers only" : `${h.stored} of ${h.selected_for_memory} tasks in Hindsight memory`}</span>}
      </div>

      {h && h.targets.length > 0 && (
        <div className="mt-4">
          <p className="text-sm font-medium">Forecast a real task, then reveal what happened</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {h.targets.map((t) => (
              <button key={t.id} onClick={() => forecastTarget(t)} disabled={!!busy}
                className="rounded border border-[var(--line)] bg-white px-3 py-2 text-left text-sm hover:border-[var(--memory)] disabled:opacity-50">
                <b>{t.id}</b> · {t.work_type} · {t.estimate}h<br /><span className="text-xs text-[var(--muted)]">{t.title.slice(0, 60)}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {h && (
        <div className="mt-4 flex flex-wrap items-end gap-3 rounded-lg border border-[var(--line)] bg-white p-4">
          <p className="w-full text-sm font-medium">Or a new task, as of {h.as_of}</p>
          <label className="text-xs">Person
            <select value={person} onChange={(e) => setPerson(e.target.value)} className="mt-1 block rounded border border-[var(--line)] px-2 py-1 text-sm">
              {h.people.map((p) => <option key={p} value={p}>{h.kind === "real" ? `developer ${p}` : p}</option>)}
            </select>
          </label>
          <label className="text-xs">Estimate (hours)
            <input type="number" min={0.25} step={0.25} value={est} onChange={(e) => setEst(Number(e.target.value))} className="mt-1 block w-24 rounded border border-[var(--line)] px-2 py-1 text-sm" />
          </label>
          <label className="flex-1 text-xs">What is it?
            <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Add CSV export to the claims report" className="mt-1 block w-full rounded border border-[var(--line)] px-2 py-1 text-sm" />
          </label>
          <button onClick={forecastNew} disabled={!!busy || !person || !(est > 0)} className="rounded bg-[var(--memory)] px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
            {busy === "new" ? "Recalling…" : "Forecast from memory"}
          </button>
        </div>
      )}

      {busy && busy !== "upload" && busy !== "new" && <p className="mt-3 text-sm text-[var(--muted)]">Recalling past tasks from Hindsight…</p>}
      {err && <p className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-[var(--slip)]">{err}</p>}
      {fc && (
        <ForecastCard f={fc}>
          {!fc.task && fc.source !== "saved" && !learn && (
            <div className="mt-3 flex flex-wrap items-end gap-3 rounded bg-[var(--paper)] p-3">
              <p className="w-full text-sm font-medium">The task is done? Record what happened, and memory learns from it.</p>
              <label className="text-xs">Real hours
                <input type="number" min={0.25} step={0.25} value={actual || ""} onChange={(e) => setActual(Number(e.target.value))} className="mt-1 block w-24 rounded border border-[var(--line)] bg-white px-2 py-1 text-sm" />
              </label>
              <button onClick={record} disabled={!!busy || !(actual > 0)} className="rounded bg-[var(--ink)] px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Record and remember</button>
            </div>
          )}
          {learn && (
            <p className="mt-3 rounded bg-[var(--paper)] px-3 py-2 text-sm">
              {learn.waiting && <>Saved as <b>{learn.id}</b>. Hindsight is reading it…</>}
              {learn.after && <><b className="text-[var(--memory)]">Memory learned from {learn.id}.</b> The same task now forecasts {hours(learn.after.expected)} (was {hours(learn.before.expected)}){learn.after.p_on_time !== null && learn.before.p_on_time !== null && <>, on-time chance {learn.after.p_on_time}% (was {learn.before.p_on_time}%)</>}.</>}
            </p>
          )}
        </ForecastCard>
      )}

      {h && (
        <section className="mt-6 rounded-lg border border-[var(--line)] bg-white p-4">
          <h3 className="font-semibold">Ask the memory directly</h3>
          <p className="mt-1 text-xs text-[var(--muted)]">Any question, answered by Hindsight&apos;s recall over this history: several search methods, then reranking. No language model is involved, so what you see is what memory holds.</p>
          <form className="mt-3 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (question.trim().length >= 3) ask(question.trim()); }}>
            <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="tasks that took much longer than estimated" aria-label="Question for memory"
              className="min-w-64 flex-1 rounded border border-[var(--line)] px-2 py-1 text-sm" />
            <button disabled={!!busy || question.trim().length < 3} className="rounded bg-[var(--memory)] px-4 py-1.5 text-sm font-semibold text-white disabled:opacity-50">{busy === "recall" ? "Recalling…" : "Recall"}</button>
          </form>
          {h.examples && h.examples.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-2 text-xs">
              {h.examples.map((q) => <button key={q} onClick={() => ask(q)} disabled={!!busy} className="rounded-full border border-[var(--line)] px-3 py-1 hover:border-[var(--memory)] disabled:opacity-50">{q}</button>)}
            </div>
          )}
          {recalled && (
            <ul ref={recalledRef} className="mt-3 space-y-2 text-sm">
              {recalled.memories.length === 0 && <li className="text-[var(--muted)]">Nothing in memory matches.</li>}
              {recalled.memories.map((m, i) => (
                <li key={i} className="border-l-2 border-[var(--memory)] pl-3">
                  {m.text}
                  <div className="mt-0.5 flex flex-wrap gap-1 text-xs text-[var(--muted)]">
                    {m.date && <span>{m.date}</span>}
                    {m.tags.map((g) => <span key={g} className="rounded bg-[var(--paper)] px-1.5">{g}</span>)}
                  </div>
                </li>
              ))}
              {recalled.source === "saved" && <li className="text-xs text-[var(--muted)]">Saved answer from the live rehearsal.</li>}
            </ul>
          )}
        </section>
      )}

      <details className="mt-6 rounded-lg border border-[var(--line)] bg-white p-4">
        <summary className="cursor-pointer text-sm font-medium">Load your team&apos;s own history (CSV)</summary>
        <p className="mt-2 text-xs text-[var(--muted)]">
          A Jira export with Original Estimate, Time Spent, Assignee, Created and Resolved works as it is. So does any CSV with columns
          estimate and actual (hours), plus optional id, title, type, assignee, created and resolved. Each row becomes a Hindsight memory on this machine.
        </p>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <label className="text-xs">Team name
            <input value={upName} onChange={(e) => setUpName(e.target.value)} placeholder="Payments team" className="mt-1 block rounded border border-[var(--line)] px-2 py-1 text-sm" />
          </label>
          <input type="file" aria-label="Your team's CSV or Jira export" accept=".csv,text/csv" onChange={(e) => setUpFile(e.target.files?.[0] ?? null)} className="text-sm" />
          <button onClick={upload} disabled={!!busy || !upFile} className="rounded bg-[var(--ink)] px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
            {busy === "upload" ? "Reading…" : "Load into memory"}
          </button>
        </div>
        {h?.kind === "upload" && h.report && (
          <p className="mt-3 text-xs text-[var(--muted)]">
            {h.report.tasks} tasks read ({h.report.first} to {h.report.last}, times in {h.report.unit}).
            {Object.entries(h.report.skipped).map(([k, v]) => ` ${v} rows skipped: ${k}.`).join("")}
            {h.report.used_row_order && " No dates found: row order is used as time."}
            {status && ` Memory: ${status.stored ?? "?"} stored, ${status.pending ?? "?"} still being read by Hindsight.`}
          </p>
        )}
        {h?.kind === "upload" && h.report?.own_test && <OwnTestResult t={h.report.own_test} />}
        {offlineReport && (
          <>
            <p className="mt-3 text-xs text-[var(--muted)]">
              {offlineReport.tasks} tasks read ({offlineReport.first} to {offlineReport.last}, times in {offlineReport.unit}).
              Offline mode: your file was tested here and not stored. Loading it into memory needs live Hindsight.
            </p>
            {offlineReport.own_test && <OwnTestResult t={offlineReport.own_test} />}
          </>
        )}
      </details>
      {curve && <p className="mt-3 text-xs text-[var(--muted)]">Data: {curve.attribution}</p>}
    </div>
  );
}
