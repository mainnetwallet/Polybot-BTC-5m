import type { AutoTradeDecision } from "../../api/types";
import { cx, fmtPx, fmtTime } from "../../lib/format";
import { reasonText } from "../../lib/autotrade";
import { Card } from "../Card";
import { EmptyState } from "../EmptyState";

const GOOD = new Set(["OK_BUY", "TAKE_PROFIT"]);
const QUIET = new Set(["OUTSIDE_WINDOW", "AUTOTRADE_STOPPED", "SLOT_BUSY"]);
const BAD = new Set(["STOP_LOSS", "KILL_SWITCH", "DAILY_LIMIT", "STALE_BOOK"]);

function dotClass(reason: string): string {
  if (GOOD.has(reason)) return "bg-up";
  if (BAD.has(reason)) return "bg-down";
  if (QUIET.has(reason)) return "bg-slate-500";
  return "bg-amber";
}

/** Plain-words feed: one line each time the decision reason changed (the backend records changes only). */
export function DecisionFeed({ decisions }: { decisions: AutoTradeDecision[] | null }) {
  const rows = (decisions ?? []).slice(0, 50);
  return (
    <Card title="Decisions" right={rows.length ? `last ${rows.length}` : null}>
      {decisions === null ? (
        <p className="py-6 text-[12.5px] text-slate-600">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState title="No decisions yet" hint="Every change of what Auto Trade is doing (and why it skips a buy) is listed here." className="py-8" />
      ) : (
        <ol className="max-h-[560px] overflow-y-auto pr-1 scrollbar">
          {rows.map((d, index) => (
            <li key={`${d.time}-${index}`} className="flex gap-3">
              <div className="flex flex-col items-center">
                <span className={cx("mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full", dotClass(d.reason))} aria-hidden="true" />
                {index < rows.length - 1 ? <span className="w-px flex-1 bg-[var(--line)]" aria-hidden="true" /> : null}
              </div>
              <div className="min-w-0 flex-1 pb-4">
                <div className="flex items-baseline justify-between gap-3 font-mono text-[12px] text-slate-500">
                  <span>{fmtTime(d.time)}</span>
                  <span>
                    {d.side ? `${d.side} ` : ""}
                    {d.ask !== null && d.ask !== undefined ? fmtPx(d.ask) : ""}
                  </span>
                </div>
                <div className="mt-0.5 text-[13.5px] text-slate-200">{reasonText(d.reason)}</div>
              </div>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}
