import { useEffect, useState } from "react";
import type { AutoTradeCompact, Mode } from "../../api/types";
import { cx } from "../../lib/format";
import { reasonText, statusView, type StatusTone } from "../../lib/autotrade";
import { ModeBadge } from "../Badges";
import { IconPause, IconPlay } from "../Icons";
import { Modal } from "../Modal";

const TONE_CLASS: Record<StatusTone, string> = {
  idle: "border-white/10 bg-white/5 text-muted",
  wait: "border-sky/25 bg-sky/10 text-sky",
  armed: "border-amber/30 bg-amber/10 text-amber",
  position: "border-up/30 bg-up/10 text-up",
  blocked: "border-amber/30 bg-amber/10 text-amber",
};

export function AutoTradeStatusChip({ view }: { view: AutoTradeCompact | null }) {
  if (!view) return <span className="chip border-white/10 bg-white/5 text-muted">Loading state</span>;
  const { label, tone } = statusView(view.status, view.reason);
  return (
    <span className={cx("chip", TONE_CLASS[tone])} title={view.reason ? reasonText(view.reason) : undefined}>
      <span className={cx("h-1.5 w-1.5 rounded-full bg-current", view.running && tone !== "idle" ? "live-dot" : "")} />
      {label}
    </span>
  );
}

interface StartModalProps {
  open: boolean;
  mode: Mode;
  windowSeconds: number | null;
  onClose: () => void;
  onConfirm: (phrase: string) => Promise<{ ok: boolean; error?: string }>;
}

/** Confirmation on START only (Stop never asks). Live additionally needs the confirmation phrase. */
function StartModal({ open, mode, windowSeconds, onClose, onConfirm }: StartModalProps) {
  const live = mode === "live";
  const [phrase, setPhrase] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setPhrase("");
      setError(null);
      setBusy(false);
    }
  }, [open]);

  const canStart = !busy && (!live || phrase.trim().length > 0);

  const confirm = async () => {
    setBusy(true);
    setError(null);
    const result = await onConfirm(phrase.trim());
    setBusy(false);
    if (result.ok) onClose();
    else setError(result.error ?? "Start rejected");
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      eyebrow={live ? "Live execution" : "Paper execution"}
      title="Start Auto Trade"
      subtitle={`Auto Trade buys on its own in the last ${windowSeconds ?? "N"} seconds of a market when every rule and guard matches. It has its own Start and Stop; the main bot is not affected.`}
      danger={live}
      footer={
        <>
          <button type="button" onClick={onClose} className="btn">
            Cancel
          </button>
          <button
            type="button"
            onClick={() => void confirm()}
            disabled={!canStart}
            className={cx("btn", live ? "btn-danger" : "btn-primary")}
          >
            {busy ? "Starting…" : live ? "Start live Auto Trade" : "Start Auto Trade"}
          </button>
        </>
      }
    >
      <div className="space-y-4 text-[13px] leading-relaxed text-slate-300">
        {live ? (
          <>
            <p className="text-down">This session submits REAL orders with real funds.</p>
            <label className="block">
              <span className="label">Type the live confirmation phrase</span>
              <input
                className="input mt-1.5"
                value={phrase}
                onChange={(event) => setPhrase(event.target.value)}
                autoComplete="off"
                spellCheck={false}
                aria-label="Live confirmation phrase"
              />
            </label>
          </>
        ) : (
          <p>Paper mode: fills are simulated against the live order book, no real funds move.</p>
        )}
        {error ? <p className="text-down">{error}</p> : null}
      </div>
    </Modal>
  );
}

interface HeaderProps {
  view: AutoTradeCompact | null;
  mode: Mode;
  killSwitch: boolean;
  busy: boolean;
  onStart: (phrase: string) => Promise<{ ok: boolean; error?: string }>;
  onStop: () => Promise<{ ok: boolean; error?: string }>;
  onResetDaily: () => Promise<{ ok: boolean; error?: string }>;
}

export function AutoTradeHeader({ view, mode, killSwitch, busy, onStart, onStop, onResetDaily }: HeaderProps) {
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [resetOpen, setResetOpen] = useState(false);
  const [resetBusy, setResetBusy] = useState(false);

  const confirmReset = async () => {
    setResetBusy(true);
    const result = await onResetDaily();
    setResetBusy(false);
    if (result.ok) setResetOpen(false);
  };
  const running = view?.running === true;
  const stillOpen = !running && view?.position != null;

  return (
    <section className="panel flex flex-wrap items-center justify-between gap-4 p-5">
      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="mr-1 text-[20px] font-semibold tracking-tight text-slate-100">Auto Trade</h1>
          <AutoTradeStatusChip view={view} />
          <ModeBadge mode={view?.mode ?? mode} />
          {killSwitch ? <span className="chip border-down/35 bg-down/10 text-down">Kill switch</span> : null}
        </div>
        <p className="max-w-2xl text-[12.5px] leading-relaxed text-muted">
          Separate system with its own Start / Stop. It does not need the main bot to be running and never starts or
          stops it.
          {stillOpen ? " Stopped: no new buys, the open position is still sold at the target or settled." : ""}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={() => setResetOpen(true)}
          disabled={busy || view === null}
          className="btn btn-ghost text-[13px]"
          title="Start today's loss / profit count again from zero"
        >
          Reset daily limit
        </button>
        {running ? (
          <button
            type="button"
            onClick={() => void onStop()}
            disabled={busy}
            className="round-go is-stop"
            aria-label="Stop Auto Trade"
            title="Stop Auto Trade"
          >
            <IconPause size={18} />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => setConfirmOpen(true)}
            disabled={busy || killSwitch || view === null}
            className="round-go"
            aria-label="Start Auto Trade"
            title="Start Auto Trade"
          >
            <IconPlay size={18} />
          </button>
        )}
      </div>

      <Modal
        open={resetOpen}
        onClose={() => setResetOpen(false)}
        eyebrow="Daily limit"
        title="Reset daily limit?"
        subtitle="Today's Auto Trade loss and profit count go back to zero, so a reached daily limit stops blocking buys. Orders, positions and history stay. Then press Start Auto Trade again."
        footer={
          <>
            <button type="button" onClick={() => setResetOpen(false)} className="btn">
              Cancel
            </button>
            <button type="button" onClick={() => void confirmReset()} disabled={resetBusy} className="btn btn-primary">
              {resetBusy ? "Resetting…" : "Reset daily limit"}
            </button>
          </>
        }
      >
        <p className="text-[13px] leading-relaxed text-slate-300">
          This also restarts the strategy's daily loss / profit count for the current mode, the same as the daily reset
          in Settings.
        </p>
      </Modal>

      <StartModal
        open={confirmOpen}
        mode={view?.mode ?? mode}
        windowSeconds={view?.window_seconds ?? null}
        onClose={() => setConfirmOpen(false)}
        onConfirm={onStart}
      />
    </section>
  );
}
