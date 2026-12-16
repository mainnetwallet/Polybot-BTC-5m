import { AutoTradeHeader } from "../components/autotrade/AutoTradeHeader";
import { DecisionFeed } from "../components/autotrade/DecisionFeed";
import { GuardPanel } from "../components/autotrade/GuardPanel";
import { LivePanel } from "../components/autotrade/LivePanel";
import { PositionCard } from "../components/autotrade/PositionCard";
import { SettingsForm } from "../components/autotrade/SettingsForm";
import { TradeHistory } from "../components/autotrade/TradeHistory";
import { useBot } from "../hooks/BotContext";
import { useAutoTrade } from "../hooks/useAutoTrade";

/** Auto Trade: its own Start/Stop, live view, guards, decisions, settings and history (all independent of stages 0-3). */
export function AutoTrade() {
  const { snapshot } = useBot();
  const at = useAutoTrade();
  const mode = snapshot?.bot.mode ?? "paper";
  const killSwitch = snapshot?.bot.kill_switch === true;

  return (
    <div className="space-y-5">
      {at.error ? <div className="panel border-down/30 p-3 text-[12.5px] text-down">{at.error}</div> : null}
      <AutoTradeHeader view={at.state} mode={mode} killSwitch={killSwitch} busy={false} onStart={at.start} onStop={at.stop} onResetDaily={at.resetDaily} />
      <LivePanel state={at.state} sellPrice={at.settings?.sell_price ?? null} />
      <PositionCard view={at.state} onSell={at.sellAll} />
      <GuardPanel state={at.state} settings={at.settings} />
      <DecisionFeed decisions={at.decisions} />
      <SettingsForm settings={at.settings} onSave={at.saveSettings} onReset={at.resetSettings} />
      <TradeHistory trades={at.trades} />
    </div>
  );
}
