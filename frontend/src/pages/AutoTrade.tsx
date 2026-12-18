import { useState } from "react";
import { AutoTradeHeader } from "../components/autotrade/AutoTradeHeader";
import { DecisionFeed } from "../components/autotrade/DecisionFeed";
import { GuardPanel } from "../components/autotrade/GuardPanel";
import { LivePanel } from "../components/autotrade/LivePanel";
import { PnlStats } from "../components/autotrade/PnlStats";
import { PositionCard } from "../components/autotrade/PositionCard";
import { SettingsForm } from "../components/autotrade/SettingsForm";
import { TradeHistory } from "../components/autotrade/TradeHistory";
import { useBot } from "../hooks/BotContext";
import { useAutoTrade } from "../hooks/useAutoTrade";

const TABS = ["Live", "Guards", "Log", "History", "Setup"] as const;
type Tab = (typeof TABS)[number];
const TAB_KEY = "polybot.autotrade.tab";

function readTab(): Tab {
  try {
    const saved = window.sessionStorage.getItem(TAB_KEY);
    return (TABS as readonly string[]).includes(saved ?? "") ? (saved as Tab) : "Live";
  } catch {
    return "Live";
  }
}

/**
 * Auto Trade: its own Start/Stop, then one sub-tab at a time (Live, Guards, Log, History, Setup) instead of one
 * long page. All of it is independent of stages 0-3.
 */
export function AutoTrade() {
  const { snapshot } = useBot();
  const at = useAutoTrade();
  const [tab, setTab] = useState<Tab>(readTab);
  const mode = snapshot?.bot.mode ?? "paper";
  const killSwitch = snapshot?.bot.kill_switch === true;

  const choose = (next: Tab) => {
    setTab(next);
    try {
      window.sessionStorage.setItem(TAB_KEY, next);
    } catch {
      /* the choice just won't be remembered */
    }
  };

  return (
    <div className="mx-auto max-w-[1100px] space-y-4">
      {at.error ? <div className="panel border-down/30 p-3 text-[12.5px] text-down">{at.error}</div> : null}
      <AutoTradeHeader view={at.state} mode={mode} killSwitch={killSwitch} busy={false} onStart={at.start} onStop={at.stop} onResetDaily={at.resetDaily} />

      <div className="subtabs" role="tablist" aria-label="Auto Trade sections">
        {TABS.map((name) => (
          <button key={name} type="button" role="tab" aria-selected={tab === name} className="subtab" onClick={() => choose(name)}>
            {name}
            {name === "Live" && at.state?.position ? <span className="h-1.5 w-1.5 rounded-full bg-up" aria-label="position open" /> : null}
          </button>
        ))}
      </div>

      {tab === "Live" ? (
        <div className="space-y-4">
          <LivePanel state={at.state} sellPrice={at.settings?.sell_price ?? null} />
          <PnlStats trades={at.trades} />
          <PositionCard view={at.state} onSell={at.sellAll} />
        </div>
      ) : null}
      {tab === "Guards" ? <GuardPanel state={at.state} settings={at.settings} /> : null}
      {tab === "Log" ? <DecisionFeed decisions={at.decisions} /> : null}
      {tab === "History" ? <TradeHistory trades={at.trades} /> : null}
      {tab === "Setup" ? <SettingsForm settings={at.settings} onSave={at.saveSettings} onReset={at.resetSettings} /> : null}
    </div>
  );
}
