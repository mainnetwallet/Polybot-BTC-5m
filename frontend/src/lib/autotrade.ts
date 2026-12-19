import type { AutoTradeSettings, AutoTradeStatus } from "../api/types";

/** Plain-words explanation of every decision reason (the feed and the status chip use these). */
export const REASON_TEXT: Record<string, string> = {
  AUTOTRADE_STOPPED: "Auto Trade is stopped",
  KILL_SWITCH: "Kill switch is on",
  BUY_GUARD_OFF: "Buy guard (BTC volatility) is blocking buys",
  DAILY_LIMIT: "Daily loss limit reached",
  STALE_BOOK: "Order book data is stale",
  OUTSIDE_WINDOW: "Outside the entry window",
  SLOT_BUSY: "A position is already open",
  ASK_BELOW_MIN: "Ask is below the entry minimum",
  ASK_ABOVE_MAX: "Ask is above the maximum price",
  CRASH_GUARD: "Price fell suddenly, waiting",
  FLIP_GUARD: "Market just flipped, waiting",
  CHOP_GUARD: "Price is jumping up and down",
  JUMP_GUARD: "A sudden price jump was detected",
  SPREAD_TOO_WIDE: "Bid/ask spread is too wide",
  Z_TOO_LOW: "BTC is too close to the price to beat",
  VOL_SPIKE: "BTC volatility just spiked",
  NO_BTC_DATA: "No BTC data yet",
  WAITING_CALM: "Waiting for the price to calm down",
  NO_HISTORY: "Collecting price history",
  BOTH_SIDES_QUALIFY: "Both sides qualify, book looks unstable",
  GAP_TOO_SMALL: "BTC gap is below the minimum",
  GAP_TREND_AGAINST: "BTC gap is moving against this side",
  MAX_ENTRIES: "Max entries for this market reached",
  OK_BUY: "All rules match, buying",
  TAKE_PROFIT: "Sell price reached",
  STOP_LOSS: "Stop loss",
};

export function reasonText(reason: string | null | undefined): string {
  if (!reason) return "—";
  return REASON_TEXT[reason] ?? reason.replace(/_/g, " ").toLowerCase();
}

export type StatusTone = "idle" | "wait" | "armed" | "position" | "blocked";

export function statusView(
  status: AutoTradeStatus | undefined,
  reason: string | null | undefined,
): { label: string; tone: StatusTone } {
  switch (status) {
    case "STOPPED_POSITION_OPEN":
      return { label: "Stopped - 1 position still open", tone: "blocked" };
    case "IN_POSITION":
      return { label: "In position", tone: "position" };
    case "WAITING_FOR_WINDOW":
      return { label: "Waiting for window", tone: "wait" };
    case "ARMED":
      return { label: "Armed", tone: "armed" };
    case "BLOCKED":
      return { label: `Blocked: ${reasonText(reason)}`, tone: "blocked" };
    default:
      return { label: "Stopped", tone: "idle" };
  }
}

export type FieldKind = "int" | "num" | "bool";

export interface FieldDef {
  key: keyof AutoTradeSettings;
  label: string;
  hint: string;
  kind: FieldKind;
  min?: number;
  max?: number;
  step?: number;
}

export interface GroupDef {
  id: string;
  title: string;
  note?: string;
  fields: FieldDef[];
}

export const GROUPS: GroupDef[] = [
  {
    id: "entry",
    title: "Entry",
    note: "Prices are USDC per share: 0.90 = 90 cents.",
    fields: [
      { key: "window_seconds", label: "Window (seconds left)", hint: "Buys only in the last N seconds of a market", kind: "int", min: 1, max: 300 },
      { key: "min_seconds_left", label: "Stop buying at (seconds left)", hint: "No entries below this many seconds left", kind: "int", min: 0, max: 299 },
      { key: "entry_min_ask", label: "First entry min ask", hint: "Lowest ask for the first buy of a market", kind: "num", min: 0.01, max: 0.98, step: 0.01 },
      { key: "reentry_min_ask", label: "Re-entry min ask", hint: "Lowest ask for every buy after a completed sell", kind: "num", min: 0.01, max: 0.98, step: 0.01 },
      { key: "max_ask", label: "Max ask", hint: "Never buy above this price (inclusive)", kind: "num", min: 0.02, max: 0.98, step: 0.01 },
      { key: "trade_amount_usdc", label: "Trade size (USDC)", hint: "Spent per buy", kind: "num", min: 0.01, max: 100000, step: 0.5 },
      { key: "max_entries_per_market", label: "Max entries per market", hint: "0 = unlimited sequential buys", kind: "int", min: 0, max: 1000 },
      { key: "min_gap_usd", label: "Min BTC gap (USD)", hint: "0 = off. Needs BTC to be this far beyond the price to beat", kind: "num", min: 0, max: 1_000_000, step: 1 },
      { key: "min_history_seconds", label: "Min history (seconds)", hint: "No buy until this much price history is collected", kind: "num", min: 0, max: 120, step: 1 },
    ],
  },
  {
    id: "gaptrend",
    title: "Gap trend guard",
    note: "Blocks UP if the falling BTC gap would drop below the minimum gap before the end (DOWN: rising).",
    fields: [
      { key: "gap_trend_guard_enabled", label: "Enabled", hint: "", kind: "bool" },
      { key: "gap_trend_lookback_seconds", label: "Lookback (s)", hint: "Gap slope is fitted over this many seconds", kind: "num", min: 0.1, max: 120, step: 1 },
      { key: "gap_trend_min_move_usd", label: "Min move (USD)", hint: "Adverse moves up to this size (per lookback) are ignored as noise", kind: "num", min: 0, max: 1_000_000, step: 0.5 },
    ],
  },
  {
    id: "exit",
    title: "Exit",
    fields: [
      { key: "sell_price", label: "Sell price", hint: "Sell when the best bid reaches this", kind: "num", min: 0.03, max: 0.99, step: 0.01 },
      { key: "stop_loss_pct", label: "Stop loss (%)", hint: "0 = off. Sell when the bid is this far below cost", kind: "num", min: 0, max: 99, step: 1 },
    ],
  },
  {
    id: "crash",
    title: "Crash guard",
    note: "Blocks a side whose price fell suddenly.",
    fields: [
      { key: "crash_guard_enabled", label: "Enabled", hint: "", kind: "bool" },
      { key: "crash_lookback_seconds", label: "Lookback (s)", hint: "Compare with the highest ask in this period", kind: "num", min: 0.1, max: 120, step: 1 },
      { key: "crash_drop", label: "Drop", hint: "Fall that trips the guard", kind: "num", min: 0.01, max: 1, step: 0.01 },
      { key: "crash_cooldown_seconds", label: "Cooldown (s)", hint: "Side stays blocked this long", kind: "num", min: 0, max: 300, step: 1 },
    ],
  },
  {
    id: "flip",
    title: "Flip guard",
    note: "Blocks both sides when the market just turned over.",
    fields: [
      { key: "flip_guard_enabled", label: "Enabled", hint: "", kind: "bool" },
      { key: "flip_lookback_seconds", label: "Lookback (s)", hint: "", kind: "num", min: 0.1, max: 120, step: 1 },
      { key: "flip_other_side_min", label: "Other side was at least", hint: "Ask of the other side that counts as a flip", kind: "num", min: 0.501, max: 0.999, step: 0.01 },
      { key: "flip_cooldown_seconds", label: "Cooldown (s)", hint: "", kind: "num", min: 0, max: 300, step: 1 },
    ],
  },
  {
    id: "chop",
    title: "Chop guard & stability",
    note: "Skips buys while the price zig-zags, resumes when calm.",
    fields: [
      { key: "chop_guard_enabled", label: "Enabled", hint: "", kind: "bool" },
      { key: "chop_window_seconds", label: "Window (s)", hint: "", kind: "num", min: 0.1, max: 120, step: 1 },
      { key: "chop_min_move", label: "Swing size", hint: "Reversal that counts as a swing", kind: "num", min: 0.001, max: 1, step: 0.01 },
      { key: "chop_max_swings", label: "Max swings", hint: "", kind: "int", min: 1, max: 100 },
      { key: "chop_min_path", label: "Min path", hint: "Total price travel before efficiency matters", kind: "num", min: 0.001, max: 10, step: 0.01 },
      { key: "chop_max_er", label: "Max efficiency ratio", hint: "Below this with enough path = chop", kind: "num", min: 0, max: 1, step: 0.05 },
      { key: "calm_seconds", label: "Calm period (s)", hint: "Stable time needed after a veto", kind: "num", min: 0, max: 60, step: 1 },
      { key: "calm_range", label: "Calm range", hint: "Largest ask range that counts as calm", kind: "num", min: 0, max: 1, step: 0.01 },
      { key: "max_spread", label: "Max spread", hint: "0 = off", kind: "num", min: 0, max: 1, step: 0.01 },
    ],
  },
  {
    id: "jump",
    title: "Jump guard",
    note: "Catches smaller sudden drops (move relative to recent noise).",
    fields: [
      { key: "jump_guard_enabled", label: "Enabled", hint: "", kind: "bool" },
      { key: "jump_lookback_seconds", label: "Lookback (s)", hint: "", kind: "num", min: 0.1, max: 60, step: 1 },
      { key: "jump_min_move", label: "Min move", hint: "", kind: "num", min: 0.001, max: 1, step: 0.01 },
      { key: "jump_z", label: "Times normal noise", hint: "", kind: "num", min: 0, max: 100, step: 1 },
    ],
  },
  {
    id: "btc",
    title: "BTC confirmation",
    note: "Judges flip risk from BTC itself (Chainlink gap vs. volatility).",
    fields: [
      { key: "min_z", label: "Min z-score", hint: "0 = off. 1.3 is about 90% model probability", kind: "num", min: 0, max: 10, step: 0.1 },
      { key: "vol_short_seconds", label: "Short volatility window (s)", hint: "", kind: "num", min: 5, max: 600, step: 5 },
      { key: "vol_long_seconds", label: "Long volatility window (s)", hint: "", kind: "num", min: 10, max: 600, step: 5 },
      { key: "vol_spike_ratio", label: "Volatility spike ratio", hint: "0 = off", kind: "num", min: 0, max: 100, step: 0.5 },
    ],
  },
  {
    id: "risk",
    title: "Risk",
    fields: [
      { key: "max_daily_loss", label: "Max daily loss (USDC)", hint: "Adds up the losing trades only (wins do not pay them back). 0 = only the global limits apply", kind: "num", min: 0, max: 1_000_000, step: 1 },
      { key: "daily_profit_target", label: "Daily profit target (USDC)", hint: "Net profit of the day; Auto Trade turns off when reached. 0 = only the global limits apply", kind: "num", min: 0, max: 1_000_000, step: 1 },
    ],
  },
];

export const ALL_FIELDS: FieldDef[] = GROUPS.flatMap((g) => g.fields);

/** Same defaults as backend/app/autotrade/config.py (used by "Reset to defaults" as a fallback display only). */
export const DEFAULTS: AutoTradeSettings = {
  window_seconds: 100,
  min_seconds_left: 0,
  entry_min_ask: 0.9,
  reentry_min_ask: 0.87,
  max_ask: 0.94,
  sell_price: 0.98,
  trade_amount_usdc: 2,
  stop_loss_pct: 15,
  max_entries_per_market: 0,
  max_daily_loss: 1,
  daily_profit_target: 0,
  min_gap_usd: 30,
  min_history_seconds: 2,
  gap_trend_guard_enabled: true,
  gap_trend_lookback_seconds: 5,
  gap_trend_min_move_usd: 2,
  crash_guard_enabled: true,
  crash_lookback_seconds: 5,
  crash_drop: 0.1,
  crash_cooldown_seconds: 10,
  flip_guard_enabled: true,
  flip_lookback_seconds: 30,
  flip_other_side_min: 0.8,
  flip_cooldown_seconds: 15,
  chop_guard_enabled: true,
  chop_window_seconds: 10,
  chop_min_move: 0.02,
  chop_max_swings: 3,
  chop_min_path: 0.08,
  chop_max_er: 0.25,
  calm_seconds: 3,
  calm_range: 0.02,
  max_spread: 0.05,
  min_z: 0.4,
  vol_short_seconds: 20,
  vol_long_seconds: 120,
  vol_spike_ratio: 2,
  jump_guard_enabled: true,
  jump_lookback_seconds: 3,
  jump_min_move: 0.05,
  jump_z: 6,
};

/** Draft values are strings while typing; booleans stay booleans. */
export type Draft = Record<string, string | boolean>;

export function toDraft(settings: AutoTradeSettings): Draft {
  const draft: Draft = {};
  for (const f of ALL_FIELDS) {
    const value = settings[f.key];
    draft[f.key] = f.kind === "bool" ? Boolean(value) : String(value);
  }
  return draft;
}

function parse(raw: string | boolean | undefined): number | null {
  if (typeof raw !== "string" || raw.trim() === "") return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

/** Field-level + cross-field validation mirroring the server. Returns key -> message. */
export function validateDraft(draft: Draft): Record<string, string> {
  const errors: Record<string, string> = {};
  const num: Record<string, number> = {};
  for (const f of ALL_FIELDS) {
    if (f.kind === "bool") continue;
    const n = parse(draft[f.key]);
    if (n === null) {
      errors[f.key] = "Enter a number";
      continue;
    }
    if (f.kind === "int" && !Number.isInteger(n)) {
      errors[f.key] = "Whole number";
      continue;
    }
    if (f.min !== undefined && n < f.min) errors[f.key] = `At least ${f.min}`;
    else if (f.max !== undefined && n > f.max) errors[f.key] = `At most ${f.max}`;
    else num[f.key] = n;
  }
  const have = (...keys: string[]) => keys.every((k) => k in num);
  if (have("entry_min_ask", "max_ask") && num.entry_min_ask >= num.max_ask) errors.entry_min_ask ||= "Must be below max ask";
  if (have("reentry_min_ask", "max_ask") && num.reentry_min_ask >= num.max_ask) errors.reentry_min_ask ||= "Must be below max ask";
  if (have("max_ask", "sell_price") && num.max_ask >= num.sell_price) errors.max_ask ||= "Must be below the sell price";
  if (have("min_seconds_left", "window_seconds") && num.min_seconds_left >= num.window_seconds) {
    errors.min_seconds_left ||= "Must be below the window";
  }
  if (have("vol_short_seconds", "vol_long_seconds") && num.vol_short_seconds >= num.vol_long_seconds) {
    errors.vol_short_seconds ||= "Must be below the long window";
  }
  return errors;
}

/** Only the fields that differ from the saved settings (keeps the PATCH small). */
export function diffDraft(draft: Draft, saved: AutoTradeSettings): Partial<AutoTradeSettings> {
  const out: Record<string, number | boolean> = {};
  for (const f of ALL_FIELDS) {
    const raw = draft[f.key];
    if (f.kind === "bool") {
      if (Boolean(raw) !== Boolean(saved[f.key])) out[f.key] = Boolean(raw);
    } else {
      const n = parse(raw);
      if (n !== null && n !== saved[f.key]) out[f.key] = n;
    }
  }
  return out as Partial<AutoTradeSettings>;
}
