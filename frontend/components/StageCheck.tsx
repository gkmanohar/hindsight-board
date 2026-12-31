"use client";

import { useState } from "react";
import { get } from "@/lib/api";

type Preflight = { checks: Record<string, string>; missing: string[]; replay_saved: boolean; ready: boolean };

/** Presenter's check before going on stage: is each dependency up, and does every click have a saved answer? */
export default function StageCheck() {
  const [pf, setPf] = useState<Preflight | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  async function run() {
    setBusy(true); setErr("");
    try { setPf(await get<Preflight>("/api/preflight")); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  const bad = (v: string) => v.startsWith("FAIL");
  return (
    <div className="mt-2">
      <button onClick={run} disabled={busy} className="rounded border border-[var(--line)] bg-white px-3 py-1.5 text-[var(--ink)] disabled:opacity-50">
        {busy ? "Checking…" : "Stage check"}
      </button>
      {err && <p className="mt-1 text-xs text-[var(--slip)]">{err}</p>}
      {pf && (
        <div className="mt-2 w-72 rounded border border-[var(--line)] bg-white p-3 text-left text-xs text-[var(--ink)]">
          <p className={`font-semibold ${pf.ready ? "text-[var(--memory)]" : "text-[var(--slip)]"}`}>
            {pf.ready ? "Ready: every click has a saved answer." : "Not ready yet."}
          </p>
          <ul className="mt-1 space-y-0.5">
            {Object.entries(pf.checks).map(([k, v]) => (
              <li key={k}><span className={bad(v) ? "text-[var(--slip)]" : "text-[var(--memory)]"}>{bad(v) ? "✗" : "✓"}</span> {k.replace(/_/g, " ")}: {v.replace(/^FAIL /, "")}</li>
            ))}
            <li><span className={pf.replay_saved ? "text-[var(--memory)]" : "text-[var(--slip)]"}>{pf.replay_saved ? "✓" : "✗"}</span> saved replay</li>
          </ul>
          {pf.missing.length > 0 && (
            <p className="mt-1 text-[var(--muted)]">No saved answer yet: {pf.missing.join(", ")}. Run <code>python scripts/rehearse.py</code>.</p>
          )}
        </div>
      )}
    </div>
  );
}
