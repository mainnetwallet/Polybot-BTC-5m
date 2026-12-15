import type { AutoTradeDecision } from "../../api/types";
import { cx, fmtPx, fmtTime } from "../../lib/format";
import { reasonText } from "../../lib/autotrade";
import { Card } from "../Card";
import { EmptyState } from "../EmptyState";

const GOOD = new Set(["OK_BUY", "TAKE_PROFIT"]);
const BAD = new Set(["STOP_LOSS", "KILL_SWITCH", "DAILY_LIMIT", "STALE_BOOK"]);

function tone(reason: string): string {
  if (GOOD.has(reason)) return "text-up";
  if (BAD.has(reason)) return "text-down";
  return "text-amber";
}

/** Plain-words feed: one line each time the decision reason changed (the backend records changes only). */
export function DecisionFeed({ decisions }: { decisions: AutoTradeDecision[] | null }) {
  const rows = (decisions ?? []).slice(0, 50);
  return (
    <Card title="Decision feed" right={rows.length ? `last ${rows.length}` : null}>
      {decisions === null ? (
        <p className="py-6 text-[12.5px] text-slate-600">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState title="No decisions yet" hint="Every change of what Auto Trade is doing (and why it skips a buy) is listed here." className="py-8" />
      ) : (
        <ul className="max-h-[360px] divide-y divide-white/5 overflow-y-auto scrollbar">
          {rows.map((d, index) => (
            <li key={`${d.time}-${index}`} className="flex items-baseline gap-3 py-1.5 text-[12.5px]">
              <span className="w-[68px] shrink-0 font-mono text-slate-500">{fmtTime(d.time)}</span>
              <span className={cx("min-w-0 flex-1", tone(d.reason))}>{reasonText(d.reason)}</span>
              <span className="shrink-0 font-mono text-slate-500">
                {d.side ? `${d.side} ` : ""}
                {d.ask !== null && d.ask !== undefined ? fmtPx(d.ask) : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
