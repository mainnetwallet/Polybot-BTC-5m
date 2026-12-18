import type { AutoTradeStats, AutoTradeTrades } from "../../api/types";
import { fmtNum, fmtSignedUsd, pnlClass } from "../../lib/format";

function StatCard({ title, stats }: { title: string; stats: AutoTradeStats | undefined }) {
  return (
    <div className="panel p-4">
      <div className="label">{title}</div>
      <div className={`mt-1.5 font-mono text-[24px] font-semibold leading-none ${pnlClass(stats?.pnl)}`}>
        {stats ? fmtSignedUsd(stats.pnl) : "—"}
      </div>
      <div className="mt-2 text-[12.5px] text-slate-300">
        {/* the backend sends the win rate in percent (0 to 100) */}
        {stats && stats.win_rate !== null ? `${fmtNum(stats.win_rate, 0)}%` : "—"} win rate
      </div>
      <div className="mt-0.5 text-[12px] text-muted">
        {stats ? `${stats.wins} won / ${stats.losses} lost · ${stats.trades} buys` : "Loading…"}
      </div>
    </div>
  );
}

/** Today and All time side by side (they used to sit at the top of the history card). */
export function PnlStats({ trades }: { trades: AutoTradeTrades | null }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <StatCard title="Today" stats={trades?.today} />
      <StatCard title="All time" stats={trades?.all_time} />
    </div>
  );
}
