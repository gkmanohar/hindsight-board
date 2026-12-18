import { RiskPhrase } from "@/lib/api";

// Underlines the exact phrases in a proposal that repeat a past failure, like a spell-checker for decisions.
export default function Highlighted({ text, phrases }: { text: string; phrases: RiskPhrase[] }) {
  const lower = text.toLowerCase();
  const spans: { start: number; end: number; r: RiskPhrase }[] = [];
  for (const r of phrases) {
    const i = lower.indexOf(r.phrase.toLowerCase());
    if (i >= 0 && !spans.some((s) => i < s.end && i + r.phrase.length > s.start)) spans.push({ start: i, end: i + r.phrase.length, r });
  }
  spans.sort((a, b) => a.start - b.start);
  const out: React.ReactNode[] = [];
  let at = 0;
  spans.forEach((s, k) => {
    out.push(text.slice(at, s.start));
    out.push(
      <mark key={k} tabIndex={0} className="group relative cursor-help rounded-sm bg-transparent text-inherit underline decoration-[var(--slip)] decoration-wavy decoration-2 underline-offset-4 focus:outline-none">
        {text.slice(s.start, s.end)}
        <span role="tooltip" className="pointer-events-none absolute left-0 top-full z-10 mt-2 hidden w-72 rounded bg-[var(--ink)] p-3 text-sm leading-snug text-white group-hover:block group-focus:block">
          <b>{s.r.decision_id}</b> {s.r.why}
        </span>
      </mark>,
    );
    at = s.end;
  });
  out.push(text.slice(at));
  return <>{out}</>;
}
