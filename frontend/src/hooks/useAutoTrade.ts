import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { AutoTradeDecision, AutoTradeSettings, AutoTradeState, AutoTradeTrades } from "../api/types";
import { useBot, type ActionResult } from "./BotContext";

const STATE_POLL_MS = 1000;
const DECISIONS_POLL_MS = 2000;
const TRADES_POLL_MS = 10000;

/**
 * One request of a kind at a time. A poll that fires while the last one is still running is dropped (a slow
 * server used to get a pile of identical requests); with `queue` it runs once more right after instead, so a
 * reload that was asked for after an order change is never lost.
 */
function useSingleFlight(task: () => Promise<void>, queue = false): () => Promise<void> {
  const taskRef = useRef(task);
  taskRef.current = task;
  const flight = useRef({ running: false, again: false });
  return useCallback(async () => {
    const f = flight.current;
    if (f.running) {
      if (queue) f.again = true;
      return;
    }
    f.running = true;
    try {
      do {
        f.again = false;
        await taskRef.current();
      } while (f.again);
    } finally {
      f.running = false;
    }
  }, [queue]);
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : "Unexpected error";
}

export interface AutoTradeData {
  state: AutoTradeState | null;
  decisions: AutoTradeDecision[] | null;
  trades: AutoTradeTrades | null;
  settings: AutoTradeSettings | null;
  /** last error of the state/settings requests (null while healthy) */
  error: string | null;
  start: (phrase?: string) => Promise<ActionResult>;
  stop: () => Promise<ActionResult>;
  sellAll: () => Promise<ActionResult>;
  /** Start today's loss / profit count again from zero (clears a reached daily limit). */
  resetDaily: () => Promise<ActionResult>;
  saveSettings: (changes: Partial<AutoTradeSettings>) => Promise<ActionResult>;
  resetSettings: () => Promise<ActionResult>;
}

/**
 * Everything the Auto Trade page shows. The WebSocket push only carries the compact `autotrade` object, so the
 * guard values, the decision feed and the history are polled while the page is open. Auto Trade has its own
 * Start / Stop: nothing here touches the main bot.
 */
export function useAutoTrade(): AutoTradeData {
  const { snapshot, dataVersion, notify } = useBot();
  const mode = snapshot?.bot.mode ?? "paper";

  const [state, setState] = useState<AutoTradeState | null>(null);
  const [decisions, setDecisions] = useState<AutoTradeDecision[] | null>(null);
  const [trades, setTrades] = useState<AutoTradeTrades | null>(null);
  const [settings, setSettings] = useState<AutoTradeSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const modeRef = useRef(mode);
  modeRef.current = mode;

  const loadState = useSingleFlight(async () => {
    try {
      setState(await api.autotrade.state());
      setError(null);
    } catch (caught) {
      setError(describe(caught));
    }
  });

  const loadDecisions = useSingleFlight(async () => {
    try {
      setDecisions(await api.autotrade.decisions());
    } catch {
      // the feed is informational; the state request already reports connection problems
    }
  });

  const loadTrades = useSingleFlight(async () => {
    try {
      setTrades(await api.autotrade.trades(modeRef.current));
    } catch {
      // keep the last history on screen
    }
  }, true);

  const loadSettings = useCallback(async () => {
    try {
      setSettings(await api.autotrade.settings());
    } catch (caught) {
      setError(describe(caught));
    }
  }, []);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  useEffect(() => {
    void loadState();
    const id = window.setInterval(() => void loadState(), STATE_POLL_MS);
    return () => window.clearInterval(id);
  }, [loadState]);

  useEffect(() => {
    void loadDecisions();
    const id = window.setInterval(() => void loadDecisions(), DECISIONS_POLL_MS);
    return () => window.clearInterval(id);
  }, [loadDecisions]);

  // history: after an order/position/log change (log rows arrive in bursts: one reload once they settle),
  // on a mode switch, and slowly in between
  useEffect(() => {
    const id = window.setTimeout(() => void loadTrades(), 400);
    return () => window.clearTimeout(id);
  }, [loadTrades, dataVersion, mode]);
  useEffect(() => {
    const id = window.setInterval(() => void loadTrades(), TRADES_POLL_MS);
    return () => window.clearInterval(id);
  }, [loadTrades]);

  const start = useCallback(
    async (phrase = ""): Promise<ActionResult> => {
      const live = modeRef.current === "live";
      try {
        setState(await api.autotrade.start(live, phrase));
        notify(
          "success",
          live ? "Auto Trade started (LIVE)" : "Auto Trade started (paper)",
          live ? "Real orders can be submitted by Auto Trade." : "Simulating fills with live Polymarket data.",
        );
        return { ok: true };
      } catch (caught) {
        const message = describe(caught);
        notify("error", "Could not start Auto Trade", message);
        return { ok: false, error: message };
      }
    },
    [notify],
  );

  const stop = useCallback(async (): Promise<ActionResult> => {
    try {
      const next = await api.autotrade.stop();
      setState(next);
      notify(
        "info",
        "Auto Trade stopped",
        next.position ? "No new buys. The open position is still managed." : "No new Auto Trade buys.",
      );
      return { ok: true };
    } catch (caught) {
      const message = describe(caught);
      notify("error", "Could not stop Auto Trade", message);
      return { ok: false, error: message };
    }
  }, [notify]);

  const sellAll = useCallback(async (): Promise<ActionResult> => {
    try {
      setState(await api.autotrade.sellAll());
      notify("success", "Sell sent", "Auto Trade shares are being sold at the market.");
      void loadTrades();
      return { ok: true };
    } catch (caught) {
      const message = describe(caught);
      notify("error", "Could not sell", message);
      return { ok: false, error: message };
    }
  }, [notify, loadTrades]);

  const resetDaily = useCallback(async (): Promise<ActionResult> => {
    try {
      setState(await api.autotrade.resetDaily());
      notify("success", "Daily limit reset", "Today's loss and profit count start again from zero. Start Auto Trade again.");
      return { ok: true };
    } catch (caught) {
      const message = describe(caught);
      notify("error", "Could not reset the daily limit", message);
      return { ok: false, error: message };
    }
  }, [notify]);

  const saveSettings = useCallback(
    async (changes: Partial<AutoTradeSettings>): Promise<ActionResult> => {
      try {
        setSettings(await api.autotrade.patchSettings(changes));
        notify("success", "Auto Trade settings saved");
        return { ok: true };
      } catch (caught) {
        const message = describe(caught);
        notify("error", "Settings not saved", message);
        return { ok: false, error: message };
      }
    },
    [notify],
  );

  const resetSettings = useCallback(async (): Promise<ActionResult> => {
    try {
      setSettings(await api.autotrade.resetSettings());
      notify("info", "Auto Trade settings reset to defaults");
      return { ok: true };
    } catch (caught) {
      const message = describe(caught);
      notify("error", "Could not reset settings", message);
      return { ok: false, error: message };
    }
  }, [notify]);

  return { state, decisions, trades, settings, error, start, stop, sellAll, resetDaily, saveSettings, resetSettings };
}
