import type { AutoTradeSettings, AutoTradeSideMetrics, AutoTradeState, Side } from "../../api/types";
import { cx, fmtNum, fmtPx } from "../../lib/format";
import { Card } from "../Card";
import { SideBadge } from "../Badges";
import { EmptyState } from "../EmptyState";

interface Row {
  label: string;
  value: string;
  blocked: boolean;
  note?: string;
}

function secs(value: number): string {
  return `${Math.ceil(value)}s`;
}

/** One line per guard of one side: current value + OK / BLOCKED (with the seconds that remain for timed blocks). */
function rowsFor(m: AutoTradeSideMetrics, s: AutoTradeSettings | null): Row[] {
  const vetoed = (reason: string) => m.vetoes.includes(reason);
  const minHistory = s?.min_history_seconds ?? 0;
  return [
    {
      label: "Crash",
      value: m.crash_blocked_s > 0 ? secs(m.crash_blocked_s) : "no sudden fall",
      blocked: m.crash_blocked_s > 0 || vetoed("CRASH_GUARD"),
    },
    {
      label: "Flip",
      value: m.flip_blocked_s > 0 ? secs(m.flip_blocked_s) : "no flip",
      blocked: m.flip_blocked_s > 0 || vetoed("FLIP_GUARD"),
    },
    {
      label: "Jump",
      value: m.jump_blocked_s > 0 ? secs(m.jump_blocked_s) : "no jump",
      blocked: m.jump_blocked_s > 0 || vetoed("JUMP_GUARD"),
    },
    {
      label: "Chop",
      value: `ER ${fmtNum(m.er, 2)} · path ${fmtNum(m.path, 3)} · ${m.swings} swings`,
      blocked: vetoed("CHOP_GUARD"),
      note: s ? `chop if ER < ${s.chop_max_er} or ≥ ${s.chop_max_swings} swings` : undefined,
    },
    {
      label: "Spread",
      value: m.spread === null ? "—" : fmtPx(m.spread, 3),
      blocked: vetoed("SPREAD_TOO_WIDE"),
      note: s && s.max_spread > 0 ? `max ${fmtPx(s.max_spread)}` : "off",
    },
    {
      label: "BTC z-score",
      value: m.z === null ? "no data" : fmtNum(m.z, 2),
      blocked: vetoed("Z_TOO_LOW") || vetoed("NO_BTC_DATA"),
      note: s && s.min_z > 0 ? `min ${s.min_z}` : "off",
    },
    {
      label: "BTC vol ratio",
      value: m.sigma_ratio === null ? "—" : fmtNum(m.sigma_ratio, 2),
      blocked: vetoed("VOL_SPIKE"),
      note: s && s.vol_spike_ratio > 0 ? `spike at ${s.vol_spike_ratio}` : "off",
    },
    {
      label: "History",
      value: `${fmtNum(m.history_s, 1)}s`,
      blocked: vetoed("NO_HISTORY") || m.history_s < minHistory,
      note: `needs ${minHistory}s`,
    },
    {
      label: "Calm wait",
      value: vetoed("WAITING_CALM") ? "waiting for calm" : "calm",
      blocked: vetoed("WAITING_CALM"),
    },
  ];
}

function SideColumn({ side, metrics, settings }: { side: Side; metrics: AutoTradeSideMetrics | undefined; settings: AutoTradeSettings | null }) {
  return (
    <div className="min-w-0">
      <div className="mb-2 flex items-center justify-between">
        <SideBadge side={side} size="sm" />
        <span className="font-mono text-[12.5px] text-muted">
          {metrics ? `${fmtPx(metrics.ask)} / ${fmtPx(metrics.bid)}` : "—"}
        </span>
      </div>
      {metrics ? (
        <ul className="divide-y divide-white/5">
          {rowsFor(metrics, settings).map((row) => (
            <li key={row.label} className="flex items-start justify-between gap-3 py-1.5 text-[12.5px]">
              <div className="min-w-0">
                <div className="text-slate-300">{row.label}</div>
                {row.note ? <div className="text-[11.5px] text-slate-600">{row.note}</div> : null}
              </div>
              <div className="flex shrink-0 flex-col items-end">
                <span className="font-mono text-slate-200">{row.value}</span>
                <span className={cx("text-[11px] font-semibold uppercase tracking-wide", row.blocked ? "text-amber" : "text-up")}>
                  {row.blocked ? "Blocked" : "OK"}
                </span>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="py-4 text-[12.5px] text-slate-600">No data for this side yet.</p>
      )}
    </div>
  );
}

export function GuardPanel({ state, settings }: { state: AutoTradeState | null; settings: AutoTradeSettings | null }) {
  const guards = state?.guards ?? {};
  const hasAny = Boolean(guards.UP || guards.DOWN);
  return (
    <Card title="Guards" right={state?.market_id ? "live values" : null}>
      {hasAny ? (
        <div className="grid gap-6 md:grid-cols-2">
          <SideColumn side="UP" metrics={guards.UP} settings={settings} />
          <SideColumn side="DOWN" metrics={guards.DOWN} settings={settings} />
        </div>
      ) : (
        <EmptyState
          title="No guard data yet"
          hint="Guard values appear while a market is being tracked. Price history is recorded for the whole market, not only inside the entry window."
          className="py-8"
        />
      )}
    </Card>
  );
}
