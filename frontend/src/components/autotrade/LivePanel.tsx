import type { AutoTradeState, Side } from "../../api/types";
import { useRemainingSeconds } from "../../hooks/useCountdown";
import { useBot } from "../../hooks/BotContext";
import { clamp, cx, fmtClock, fmtPx, shortId } from "../../lib/format";
import { Card } from "../Card";
import { SideBadge } from "../Badges";

const SCALE_MIN = 0.8;
const SCALE_MAX = 1;

function pct(price: number): number {
  return clamp(((price - SCALE_MIN) / (SCALE_MAX - SCALE_MIN)) * 100, 0, 100);
}

/** 0.80 - 1.00 scale: the shaded band is where Auto Trade may buy, the line is the sell price, the dot is the ask. */
function AskBand({
  side,
  ask,
  bid,
  min,
  max,
  sell,
  eligible,
}: {
  side: Side;
  ask: number | null;
  bid: number | null;
  min: number;
  max: number;
  sell: number | null;
  eligible: boolean;
}) {
  const up = side === "UP";
  return (
    <div className={cx("rounded-2xl border bg-white/[0.02] p-4", up ? "border-up/30" : "border-down/30")}>
      <div className="flex items-center justify-between gap-3">
        <SideBadge side={side} />
        <div className="text-right font-mono text-[13px] text-slate-300">
          <span className="text-muted">ask </span>
          <span className={cx("text-[18px] font-semibold", eligible ? (up ? "text-up" : "text-down") : "text-slate-100")}>
            {fmtPx(ask)}
          </span>
          <span className="ml-3 text-muted">bid </span>
          {fmtPx(bid)}
        </div>
      </div>
      <div className="relative mt-4 h-2 rounded-full bg-white/[0.06]" role="img" aria-label={`${side} ask ${fmtPx(ask)}`}>
        <div
          className="absolute inset-y-0 rounded-full bg-sky/30"
          style={{ left: `${pct(min)}%`, width: `${Math.max(0, pct(max) - pct(min))}%` }}
        />
        {sell !== null ? <div className="absolute -inset-y-1 w-px bg-up/80" style={{ left: `${pct(sell)}%` }} /> : null}
        {ask !== null ? (
          <div
            className={cx(
              "absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-[var(--card)]",
              eligible ? "bg-up" : "bg-slate-300",
            )}
            style={{ left: `${pct(ask)}%` }}
          />
        ) : null}
      </div>
      <div className="mt-2 flex justify-between font-mono text-[11px] text-slate-600">
        <span>{SCALE_MIN.toFixed(2)}</span>
        <span>
          buy {fmtPx(min)} – {fmtPx(max)}
        </span>
        <span>{SCALE_MAX.toFixed(2)}</span>
      </div>
    </div>
  );
}

/** A ring that fills as the entry window runs down, with the time left in the middle. */
function CountdownRing({ progress, label, active }: { progress: number; label: string; active: boolean }) {
  const radius = 44;
  const circumference = 2 * Math.PI * radius;
  return (
    <div className="relative h-[120px] w-[120px] shrink-0">
      <svg viewBox="0 0 104 104" className="h-full w-full -rotate-90" aria-hidden="true">
        <circle cx="52" cy="52" r={radius} fill="none" stroke="var(--line)" strokeWidth="8" />
        <circle
          cx="52"
          cy="52"
          r={radius}
          fill="none"
          stroke={active ? "var(--tap)" : "var(--stage-1)"}
          strokeWidth="8"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={circumference * (1 - progress / 100)}
          style={{ transition: "stroke-dashoffset 300ms linear" }}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="font-mono text-[26px] font-semibold leading-none text-slate-100">{label}</span>
        <span className="mt-1 text-[11px] text-muted">left</span>
      </div>
    </div>
  );
}

export function LivePanel({ state, sellPrice }: { state: AutoTradeState | null; sellPrice: number | null }) {
  const { snapshot } = useBot();
  const remaining = useRemainingSeconds();
  const secondsLeft = remaining ?? state?.seconds_left ?? null;
  const windowSeconds = state?.window_seconds ?? 100;
  const progress = secondsLeft === null ? 0 : clamp(((windowSeconds - secondsLeft) / windowSeconds) * 100, 0, 100);
  const inWindow = secondsLeft !== null && secondsLeft <= windowSeconds && secondsLeft > 0;
  const marketId = state?.market_id ?? snapshot?.market?.market_id ?? null;
  const min = state?.next_min_ask ?? 0.9;
  const max = state?.max_ask ?? 0.94;

  const eligible = (side: Side): boolean => {
    const ask = state?.quotes?.[side]?.ask;
    return inWindow && typeof ask === "number" && ask >= min && ask <= max;
  };

  return (
    <Card
      title="Live market"
      right={<span className="mono text-[12.5px]">{marketId ? shortId(marketId) : "no market"}</span>}
    >
      <div className="flex flex-wrap items-center gap-6">
        <CountdownRing progress={progress} label={fmtClock(secondsLeft)} active={inWindow} />
        <div className="grid min-w-0 flex-1 gap-4 sm:grid-cols-3">
          <div>
            <div className="label">Entry window</div>
            <div className={cx("mt-1.5 text-[15px] font-semibold", inWindow ? "text-[var(--tap)]" : "text-slate-300")}>
              {inWindow ? "Open" : secondsLeft !== null && secondsLeft > windowSeconds ? "Opens later" : "Closed"}
            </div>
            <div className="mt-0.5 font-mono text-[12px] text-muted">last {windowSeconds} s</div>
          </div>
          <div>
            <div className="label">Next entry min ask</div>
            <div className="mt-1.5 font-mono text-[22px] font-semibold leading-none text-slate-100">{fmtPx(min)}</div>
          </div>
          <div>
            <div className="label">Cycle in this market</div>
            <div className="mt-1.5 font-mono text-[22px] font-semibold leading-none text-slate-100">
              {state ? state.cycle : "—"}
              <span className="ml-2 text-[13px] font-normal text-muted">
                {state ? `${state.entries} ${state.entries === 1 ? "entry" : "entries"}` : ""}
              </span>
            </div>
          </div>
        </div>
      </div>

      <div className="mt-5 grid gap-4 md:grid-cols-2">
        {(["UP", "DOWN"] as const).map((side) => (
          <AskBand
            key={side}
            side={side}
            ask={state?.quotes?.[side]?.ask ?? null}
            bid={state?.quotes?.[side]?.bid ?? null}
            min={min}
            max={max}
            sell={sellPrice}
            eligible={eligible(side)}
          />
        ))}
      </div>
    </Card>
  );
}
