import { useState } from "react";
import type { AutoTradeCompact } from "../../api/types";
import { fmtNum, fmtPx, fmtSignedUsd, pnlClass } from "../../lib/format";
import { Card } from "../Card";
import { SideBadge } from "../Badges";
import { EmptyState } from "../EmptyState";

export function PositionCard({
  view,
  onSell,
}: {
  view: AutoTradeCompact | null;
  onSell: () => Promise<{ ok: boolean; error?: string }>;
}) {
  const [busy, setBusy] = useState(false);
  const position = view?.position ?? null;

  const sell = async () => {
    setBusy(true);
    await onSell();
    setBusy(false);
  };

  return (
    <Card
      title="Current position"
      right={position ? <SideBadge side={position.side} size="sm" /> : null}
    >
      {position ? (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-5">
            <Field label="Entry" value={fmtPx(position.entry_price)} />
            <Field label="Shares" value={fmtNum(position.shares, 2)} />
            <Field label="Bid now" value={fmtPx(position.bid)} />
            <Field label="Target" value={fmtPx(position.target)} />
            <div>
              <div className="label">PnL</div>
              <div className={`mt-1.5 font-mono text-[20px] font-semibold ${pnlClass(position.pnl)}`}>
                {fmtSignedUsd(position.pnl)}
              </div>
            </div>
          </div>
          {position.pending ? <p className="text-[12.5px] text-amber">Order still being confirmed…</p> : null}
          <div className="flex items-center justify-between gap-3">
            <p className="text-[12.5px] text-muted">
              Sold automatically when the bid reaches the target; held to settlement if the market ends first.
            </p>
            <button type="button" onClick={() => void sell()} disabled={busy} className="btn btn-danger shrink-0">
              {busy ? "Selling…" : "Sell now"}
            </button>
          </div>
        </div>
      ) : (
        <EmptyState
          title="No open Auto Trade position"
          hint="A buy appears here the moment every rule and guard matches."
          className="py-8"
        />
      )}
    </Card>
  );
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="label">{label}</div>
      <div className="mt-1.5 font-mono text-[20px] font-semibold text-slate-100">{value}</div>
    </div>
  );
}
