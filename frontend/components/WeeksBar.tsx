// Plan versus forecast on one scale. The grey tick is the team's estimate; the colored bar is the forecast.
export default function WeeksBar({ estimate, forecast, color, max }: { estimate: number; forecast: number; color: string; max: number }) {
  const pct = (w: number) => `${Math.min(100, (w / max) * 100)}%`;
  const slip = forecast > estimate * 1.15;
  return (
    <div className="mt-3" role="img" aria-label={`Team estimate ${estimate} weeks, forecast ${forecast} weeks`}>
      <div className="relative h-5 rounded-sm bg-[var(--paper)]">
        <div key={forecast} className="grow absolute inset-y-0 left-0 rounded-sm" style={{ width: pct(forecast), background: color }} />
        <div className="absolute -inset-y-1 w-0.5 bg-[var(--ink)]" style={{ left: pct(estimate) }} />
      </div>
      <div className="mt-1 flex justify-between text-xs text-[var(--muted)]">
        <span>Team plans {estimate} weeks</span>
        <span style={{ color: slip ? "var(--slip)" : undefined }}>{slip ? `+${(forecast - estimate).toFixed(1)} weeks over plan` : "within plan"}</span>
      </div>
    </div>
  );
}
