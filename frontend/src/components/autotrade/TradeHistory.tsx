import type { AutoTradeTrades } from "../../api/types";
import { fmtDateTime, fmtNum, fmtPx, fmtSignedUsd, pnlClass, shortId } from "../../lib/format";
import { Card } from "../Card";
import { SideBadge } from "../Badges";
import { EmptyState } from "../EmptyState";

export function TradeHistory({ trades }: { trades: AutoTradeTrades | null }) {
  const rows = trades?.history ?? [];
  return (
    <Card title="Trades" right={trades ? `${trades.mode} mode · Today and All time are on the Live tab` : null}>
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
