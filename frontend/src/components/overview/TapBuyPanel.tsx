import { useEffect, useRef, useState } from "react";
import type { DirectionHint, Side } from "../../api/types";
import { useBot } from "../../hooks/BotContext";
import { cx, fmtUsdGrouped, isNum } from "../../lib/format";
import { useTapAmounts, useTapEnabled, useTapMinAsk } from "../../lib/prefs";
import { TAP_COLOR } from "../../lib/stages";
import { IconGear, IconLock } from "../Icons";
import { Modal } from "../Modal";

/** how long all tap buttons stay locked after a tap (the server ignores a second tap in this window too) */
const LOCK_MS = 1000;

/** used when neither the saved setting nor the server gives a minimum: a side under 40¢ cannot be tapped */
const DEFAULT_MIN_ASK = 0.4;

/** 0.4 -> "40", 0.375 -> "37.5" (the minimum is shown in cents) */
function centsText(price: number): string {
  return String(Math.round(price * 1000) / 10);
}

function cents(price: number | null | undefined): string {
  if (!isNum(price)) return "—";
  const c = price * 100;
  return `${c >= 10 ? c.toFixed(0) : c.toFixed(1).replace(/\.0$/, "")}¢`;
}

function money(amount: number): string {
  return Number.isInteger(amount) ? `$${amount}` : `$${amount.toFixed(2)}`;
}

/** What `amount` pays if the side wins: shares bought at the ask, one dollar each. */
function winAmount(amount: number, ask: number | null | undefined): string {
  if (!isNum(ask) || ask <= 0) return "—";
  const win = amount / ask;
  return win >= 1000 ? `$${Math.round(win).toLocaleString("en-US")}` : `$${win.toFixed(win >= 100 ? 0 : 2).replace(/\.00$/, "")}`;
}

/** 0.723 -> "72%" */
function pct(p: number | undefined): string {
  return isNum(p) ? `${Math.round(p * 100)}%` : "—";
}

/** edge in cents with a sign: 0.043 -> "+4¢", -0.12 -> "-12¢" */
function edgeText(edge: number | null | undefined): string {
  if (!isNum(edge)) return "—";
  const c = Math.round(edge * 100);
  return `${c > 0 ? "+" : ""}${c}¢`;
}

/** "Strong Down", "Lean Up" or, under 65%, "Slight Down": the line always names the side it expects to win (the % follows it). */
function hintHeadline(hint: DirectionHint): string {
  const side = hint.lean === "UP" ? "Up" : "Down";
  const word = hint.strength === "strong" ? "Strong " : hint.strength === "toss-up" ? "Slight " : "Lean ";
  return `${word}${side}`;
}

/**
 * The direction hint line: which way the round leans (gap to the price to beat, time left, volatility) and the
 * edge (win chance minus ask minus taker fee) of that same side. When the other side is the cheaper one the
 * tooltip says so; the line itself never switches sides. It is a hint, never a prediction, and it does not touch any buy.
 */
function HintLine({ hint }: { hint: DirectionHint | undefined }) {
  if (!hint || !hint.available || !hint.lean) {
    return (
      <div className="tap-hint is-none" title="Direction hint">
        <span>{hint?.reason ? `Hint: ${hint.reason}` : "Hint: waiting for data"}</span>
      </div>
    );
  }
  // the edge of the side the headline names, so the line never says one side and prices the other
  const edge = hint.lean === "UP" ? hint.edge_up : hint.edge_down;
  const valueSide =
    hint.best_side && hint.best_side !== hint.lean && isNum(hint.best_edge) && hint.best_edge > 0 ? hint.best_side : null;
  const tone = hint.strength === "toss-up" ? "is-flat" : hint.lean === "UP" ? "is-up" : "is-down";
  const gap = isNum(hint.gap) ? `${hint.gap >= 0 ? "+" : "-"}$${Math.abs(hint.gap).toFixed(0)}` : "—";
  return (
    <div
      className={cx("tap-hint", tone)}
      title={
        `Hint only, not a prediction. BTC is ${gap} from the price to beat with ${Math.round(hint.seconds_left ?? 0)} s left ` +
        `(Up ${pct(hint.p_up)} / Down ${pct(hint.p_down)}). Edge = win chance minus the ask minus the taker fee, before slippage ` +
        `(Up ${edgeText(hint.edge_up)}, Down ${edgeText(hint.edge_down)}).` +
        (valueSide
          ? ` The market prices ${valueSide === "UP" ? "Up" : "Down"} lower than this hint does (${edgeText(hint.best_edge)}): that is a price difference, not a call that it wins.`
          : "")
      }
    >
      <span className="tap-hint-lean">{hintHeadline(hint)}</span>
      <b>{pct(hint.p_lean)}</b>
      <span className="tap-hint-gap">gap {gap}</span>
      <span className={cx("tap-hint-edge", isNum(edge) && (edge > 0.02 ? "is-pos" : edge < 0 ? "is-neg" : undefined))}>edge {edgeText(edge)}</span>
    </div>
  );
}

/**
 * One-tap buy: UP and DOWN each have three dollar buttons. One click on a button is one market buy,
 * nothing to confirm. The buttons lock for a second after every tap, so a double click buys once.
 *
 * The panel is OFF by default (gear = settings: ON/OFF switch + the three amounts), so a stray click can
 * never buy. The panel is always open on the web (no fold).
 * The shares are tagged "One-tap": held to settlement or sold by hand, the strategy never touches them.
 */
export function TapBuyPanel({ className }: { className?: string }) {
  const { snapshot, tapBuy } = useBot();
  const [amounts, setAmounts] = useTapAmounts();
  const [enabled, setEnabled] = useTapEnabled();
  const [savedMinAsk, setSavedMinAsk] = useTapMinAsk();
  const [locked, setLocked] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [draft, setDraft] = useState<string[]>(["", "", ""]);
  const [draftOn, setDraftOn] = useState(false);
  const [draftMin, setDraftMin] = useState("40");
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  if (!snapshot) return null;

  const limits = snapshot.tap ?? { min_usdc: 1, max_usdc: 100, cooldown_ms: LOCK_MS };
  // the owner's own minimum (saved in this browser) wins; without one, the server's default
  const minAsk = savedMinAsk ?? (isNum(limits.min_ask) ? limits.min_ask : DEFAULT_MIN_ASK);
  const market = snapshot.market;
  const cash = snapshot.account.balance;
  // below the 1 USDC minimum nothing can be bought (exactly 1 or more is fine);
  // above it, a button whose amount is more than the cash stays off
  const lowCash = isNum(cash) && cash < limits.min_usdc;
  const noCash = (amount: number) => isNum(cash) && amount > cash;
  const ended = !market || market.remaining_seconds <= 0;
  const stale = typeof snapshot.config.stale_data_max_age_ms === "number" ? snapshot.config.stale_data_max_age_ms : null;

  let blocked: string | null = null;
  if (!enabled) blocked = "Off · press ON to buy";
  else if (snapshot.bot.kill_switch) blocked = "Kill switch is on";
  else if (!(snapshot.bot.manual_ready ?? snapshot.bot.status === "RUNNING")) blocked = "Live trading is off in .env";
  else if (ended) blocked = "Waiting for the next market";
  else if (lowCash) blocked = "Not enough cash";

  const sideInfo = (side: Side) => {
    const book = side === "UP" ? snapshot.books.up : snapshot.books.down;
    const ask = book?.best_ask ?? null;
    const old = isNum(book?.age_ms) && stale !== null ? book.age_ms > stale : false;
    // a very cheap side (the market already went the other way): its buttons stay off so a stray click cannot buy
    const cheap = isNum(ask) && ask < minAsk - 1e-9;
    return { ask, old, cheap };
  };

  const tap = (side: Side, amount: number) => {
    if (!enabled || locked || busy !== null || blocked || noCash(amount) || sideInfo(side).cheap) return;
    setLocked(true);
    setBusy(`${side}:${amount}`);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setLocked(false), LOCK_MS);
    void tapBuy(side, amount, minAsk).finally(() => setBusy(null));
  };

  const openSettings = () => {
    setDraft(amounts.map(String));
    setDraftOn(enabled);
    setDraftMin(centsText(minAsk));
    setSettingsOpen(true);
  };
  const draftValid = draft.every((value) => {
    const n = Number(value);
    return value.trim() !== "" && Number.isFinite(n) && n >= limits.min_usdc && n <= limits.max_usdc;
  });
  const draftMinValid = draftMin.trim() !== "" && Number.isFinite(Number(draftMin)) && Number(draftMin) >= 0 && Number(draftMin) <= 99;
  const save = () => {
    if (!draftValid || !draftMinValid) return;
    setAmounts(draft.map((value) => Number(value)));
    setSavedMinAsk(Number(draftMin) / 100);
    setEnabled(draftOn);
    setSettingsOpen(false);
  };

  return (
    <section
      className={cx("tap-panel", !enabled && "is-off", className)}
      aria-label="One-tap buy"
      style={{ ["--tap-accent" as string]: TAP_COLOR }}
    >
      <header className="tap-head">
        <div className="tap-title">
          <span className="tap-bolt" aria-hidden="true">⚡</span>
          <span className="tap-name">One-tap buy</span>
        </div>
        <div className="tap-tools">
          <button
            type="button"
            className={cx("tap-toggle", enabled && "is-on")}
            onClick={() => setEnabled(!enabled)}
            aria-pressed={enabled}
            title={enabled ? "One-tap buy is ON, click to turn OFF" : "One-tap buy is OFF, click to turn ON"}
          >
            {enabled ? "ON" : "OFF"}
          </button>
          <button type="button" className="tap-icon" onClick={openSettings} aria-label="One-tap settings" title="Settings: ON/OFF and amounts">
            <IconGear size={16} />
          </button>
        </div>
      </header>

      <HintLine hint={snapshot.hint} />

      <div className="tap-grid">
        {(["UP", "DOWN"] as const).map((side) => {
          const { ask, old, cheap } = sideInfo(side);
          const noAsk = !isNum(ask);
          return (
            <div key={side} className={cx("tap-row", side === "UP" ? "tap-up" : "tap-down")}>
              <div className="tap-side" title={old ? "Order book is out of date" : "Best ask"}>
                <span>{side === "UP" ? "Up" : "Down"}</span>
                <b className={old ? "tap-old" : cheap ? "tap-cheap" : undefined}>{noAsk ? "--" : cents(ask)}</b>
              </div>
              {amounts.map((amount) => {
                const key = `${side}:${amount}`;
                const off = !enabled || Boolean(blocked) || noAsk || old || cheap || locked || busy !== null || noCash(amount);
                return (
                  <button
                    key={key}
                    type="button"
                    className={cx("tap-btn", busy === key && "is-busy")}
                    disabled={off}
                    onClick={() => tap(side, amount)}
                    title={`Buy ${money(amount)} of ${side} at the market now`}
                  >
                    <span className="tap-amt">{busy === key ? "…" : money(amount)}</span>
                    <span className="tap-win">win {winAmount(amount, ask)}</span>
                  </button>
                );
              })}
            </div>
          );
        })}
      </div>

      <footer className={cx("tap-foot", blocked && "is-warn")}>
        {blocked ? (
          <>
            {!enabled ? <IconLock size={12} /> : null}
            <span className="tap-foot-text">{blocked}</span>
          </>
        ) : null}
        <span className="tap-cash" title="Cash available">{fmtUsdGrouped(snapshot.account.balance)}</span>
      </footer>

      <Modal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        eyebrow="One-tap buy"
        title="Settings"
        subtitle="Saved in this browser. Nothing changes until you press Save."
        maxWidth="max-w-md"
        footer={
          <>
            <button type="button" className="btn btn-ghost" onClick={() => setSettingsOpen(false)}>
              Cancel
            </button>
            <button type="button" className="btn btn-primary" onClick={save} disabled={!draftValid || !draftMinValid}>
              Save
            </button>
          </>
        }
      >
        <div className="tap-set">
          <div className="tap-set-switch">
            <div>
              <div className="tap-set-title">{draftOn ? "One-tap buy is ON" : "One-tap buy is OFF"}</div>
              <p className="tap-set-sub">
                {draftOn ? "A click on a dollar button buys at once." : "The buttons are locked: a stray click cannot buy."}
              </p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={draftOn}
              aria-label="One-tap buy on or off"
              className={cx("tap-switch", draftOn && "is-on")}
              onClick={() => setDraftOn((on) => !on)}
            >
              <span />
            </button>
          </div>

          <div>
            <div className="tap-set-title">Buy amounts (USDC)</div>
            <div className="tap-set-fields">
              {draft.map((value, index) => (
                <label key={index} className="tap-field">
                  <span>$</span>
                  <input
                    inputMode="decimal"
                    value={value}
                    aria-label={`Amount ${index + 1}`}
                    onChange={(event) => setDraft((prev) => prev.map((v, i) => (i === index ? event.target.value : v)))}
                  />
                </label>
              ))}
            </div>
            <p className="tap-set-sub">
              Each from ${limits.min_usdc} to ${limits.max_usdc}.
            </p>
          </div>

          <div>
            <div className="tap-set-title">Lowest share price (¢)</div>
            <div className="tap-set-fields">
              <label className="tap-field">
                <input
                  inputMode="decimal"
                  value={draftMin}
                  aria-label="Lowest share price in cents"
                  onChange={(event) => setDraftMin(event.target.value)}
                />
                <span>¢</span>
              </label>
            </div>
            <p className="tap-set-sub">
              The buttons of a side priced under this stay off (0 to 99, 0 = no minimum). Default 40.
            </p>
          </div>
        </div>
      </Modal>
    </section>
  );
}
