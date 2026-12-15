import type { AutoTradeStats, AutoTradeTrades } from "../../api/types";
import { fmtDateTime, fmtNum, fmtPx, fmtSignedUsd, pnlClass, shortId } from "../../lib/format";
import { Card } from "../Card";
import { SideBadge } from "../Badges";
import { EmptyState } from "../EmptyState";

function StatBlock({ title, stats }: { title: string; stats: AutoTradeStats | undefined }) {
  return (
    <div className="rounded-xl border border-white/5 bg-white/[0.02] p-3">
      <div className="label">{title}</div>
      <div className="mt-2 grid grid-cols-3 gap-2 text-[12.5px]">
        <div>
          <div className="text-slate-500">Trades</div>
          <div className="font-mono text-slate-100">{stats ? stats.trades : "—"}</div>
        </div>
        <div>
          <div className="text-slate-500">Win rate</div>
          <div className="font-mono text-slate-100">
            {stats && stats.win_rate !== null ? `${fmtNum(stats.win_rate * 100, 0)}%` : "—"}
          </div>
        </div>
        <div>
          <div className="text-slate-500">PnL</div>
          <div className={`font-mono ${pnlClass(stats?.pnl)}`}>{stats ? fmtSignedUsd(stats.pnl) : "—"}</div>
        </div>
      </div>
    </div>
  );
}

export function TradeHistory({ trades }: { trades: AutoTradeTrades | null }) {
  const rows = trades?.history ?? [];
  return (
    <Card title="Trade history" right={trades ? `${trades.mode} mode` : null}>
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <StatBlock title="Today" stats={trades?.today} />
        <StatBlock title="All time" stats={trades?.all_time} />
      </div>
      {trades === null ? (
        <p className="py-6 text-[12.5px] text-slate-600">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState title="No Auto Trade orders yet" hint="Buys and sells made by Auto Trade are listed here, separate from the strategy stages." className="py-8" />
      ) : (
        <div className="overflow-x-auto scrollbar">
          <table className="data-table">
            <thead>
              <tr>
                <th>Time</th>
                <th>Market</th>
                <th>Side</th>
                <th>Action</th>
                <th className="text-right">Price</th>
                <th className="text-right">Shares</th>
                <th className="text-right">Result</th>
                <th className="text-right">PnL</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td className="whitespace-nowrap font-mono text-slate-400">{fmtDateTime(row.time)}</td>
                  <td className="font-mono text-slate-500">{shortId(row.market_id)}</td>
                  <td>
                    <SideBadge side={row.side} size="sm" />
                  </td>
                  <td>{row.action}</td>
                  <td className="text-right font-mono">{fmtPx(row.price)}</td>
                  <td className="text-right font-mono">{fmtNum(row.shares, 2)}</td>
                  <td className="text-right">{row.result ?? "—"}</td>
                  <td className={`text-right font-mono ${pnlClass(row.pnl)}`}>{row.pnl === null ? "—" : fmtSignedUsd(row.pnl)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
