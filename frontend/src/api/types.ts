export type Mode = "paper" | "live";
export type Side = "UP" | "DOWN";

export interface BookSnapshot {
  token_id: string;
  market_id: string;
  side: Side;
  best_bid: number | null;
  best_ask: number | null;
  bid_size: number | null;
  ask_size: number | null;
  /** best 4 ask levels, lowest price first, as [price, size] */
  asks?: Array<[number, number]>;
  /** best 4 bid levels, highest price first, as [price, size] */
  bids?: Array<[number, number]>;
  updated_at_ms: number;
  age_ms: number | null;
  source: string;
}

export interface MarketSnapshot {
  market_id: string;
  slug: string;
  event_slug: string;
  window_start: string;
  window_end: string;
  remaining_seconds: number;
  duration_seconds: number;
  up_token_id: string;
  down_token_id: string;
  status: string;
}

export interface StrategyState {
  name: string;
  in_window: boolean;
  remaining_seconds: number | null;
  up_ask: number | null;
  down_ask: number | null;
  up_armed: boolean;
  down_armed: boolean;
  reason: string;
  stage1_threshold: number;
  stage1_seconds: number;
  stage1_max_ask: number;
  /** the fields below are already sent by the backend snapshot; optional so older servers still type-check */
  stage2_max_ask?: number;
  stage2_max_spread?: number;
  stage3_max_ask?: number;
  stage3_max_spread?: number;
  stage3_min_stop_headroom?: number;
  sell_floor_tolerance_ticks?: number;
  stage3_mid_seconds?: number;
  stage3_mid_stop_loss_pct?: number;
  stage3_last_seconds?: number;
  stage3_last_seconds_stop_loss_pct?: number;
  stage1_block_ask: number;
  stage2_block_ask: number;
  stage3_block_ask: number;
  stage1_enabled: boolean;
  stage2_enabled: boolean;
  stage3_enabled: boolean;
  stage2_seconds: number;
  stage2_threshold: number;
  stage3_seconds: number;
  stage3_threshold: number;
  stage0_enabled: boolean;
  stage0_start_seconds: number;
  stage0_end_seconds: number;
  stage0_min_ask: number;
  stage0_max_ask: number;
  stage0_early_max_ask: number;
  stage0_block_ask: number;
  stage0_min_price_gap_usd: number;
  stage0_high_min_price_gap_usd: number;
  stage0_mid_from_ask: number;
  stage0_high_from_ask: number;
  stage0_take_profit_pct_low: number;
  stage0_take_profit_pct_mid: number;
  stage0_take_profit_pct_high: number;
  stage0_sell_cap_price: number;
  stage1_sell_enabled: boolean;
  stage1_sell_max_buy: number;
  stage1_take_profit_pct: number;
  stage1_sell_price_high: number;
  stage2_sell_enabled: boolean;
  stage2_sell_price: number;
  stage0_stop_loss_pct: number;
  stage1_stop_loss_pct: number;
  stage2_stop_loss_pct: number;
  stage3_stop_loss_pct: number;
  stage0_high_buy_price: number;
  stage0_high_buy_stop_loss_pct: number;
  stage0_high_buy_after_pct: number;
  conflict_policy: string;
  duplicate_policy: string;
}

export interface AccountState {
  mode: Mode;
  balance: number;
  starting_balance: number;
  realized_pnl: number;
  unrealized_pnl: number;
  daily_pnl: number;
  trades_today: number;
  positions_awaiting_settlement?: number;
  pending_redeems?: number;
}

export interface PositionRow {
  id: number;
  market_id: string;
  side: Side;
  size: number;
  avg_price: number;
  cost_basis: number;
  fees: number;
  unrealized_pnl: number;
  realized_pnl: number;
  /** "" = strategy stages 0-3, "tap" = one-tap buy */
  tag?: string;
  status: string;
  resolution: string | null;
  awaiting_settlement?: boolean;
  opened_at: string | null;
  closed_at: string | null;
}

export interface SellableHolding {
  market_id: string;
  side: Side;
  stage: number;
  size: number;
  /** average price this stage paid per share, when known */
  entry_price?: number | null;
}

/** A limit sell kept by the bot (code), not an exchange order: it sells at the market once the bid reaches `price`. */
export interface LimitRow {
  market_id: string;
  side: Side;
  /** 0-3 = a strategy stage, 9 = the one-tap buys */
  stage: number;
  /** share price, 0.01 to 0.99 */
  price: number;
  set_at?: string;
}

/** A limit buy kept by the bot (code), not an exchange order: it buys `amount` USDC once the best ask is at or below `price`. */
export interface BuyLimitRow {
  market_id: string;
  side: Side;
  /** share price, 0.01 to 0.99: the buy never pays more than this */
  price: number;
  /** USDC to spend */
  amount: number;
  set_at?: string;
}

export interface OrderRow {
  id: number;
  market_id: string;
  side: Side;
  stage?: number;
  /** true for one-tap buys and their sells (stage 9 on the server) */
  tap?: boolean;
  action?: "BUY" | "SELL";
  status: string;
  requested_notional: number;
  requested_price: number;
  submitted_price: number | null;
  filled_size: number;
  avg_fill_price: number | null;
  fee: number;
  route?: "proxy" | "direct" | null;
  exchange_order_id: string | null;
  error?: string | null;
  reason?: string;
  result?: "WIN" | "LOSS" | "OPEN" | null;
  result_pnl?: number | null;
  created_at: string;
}

export interface LastOrder {
  order_id: number | null;
  side: Side;
  status: string;
  reason: string;
  filled_size: number;
  avg_price: number | null;
  exchange_order_id: string | null;
  error: string | null;
  ts?: string;
}

export interface LiveReadiness {
  live_enabled: boolean;
  geo_verified: boolean;
  credentials_present: boolean;
  funder_configured: boolean;
  ready: boolean;
  reasons: string[];
  balance: number | null;
}

export interface BtcState {
  price: number | null;
  price_to_beat: number | null;
  price_to_beat_source: string | null;
  price_source?: string | null;
  diff: number | null;
  age_ms: number | null;
  stale: boolean;
  connected: boolean;
  enabled: boolean;
  last_error: string | null;
  ticks?: number;
  reconnects?: number;
  ws_mode?: number;
  price_to_beat_error?: string | null;
}

/**
 * One-tap direction hint (backend app/strategy/hint.py): which way the round leans, from the gap to the
 * price to beat, the time left and recent volatility. A hint, not a prediction: 5-minute BTC is close to a coin flip.
 */
export interface DirectionHint {
  available: boolean;
  /** why there is no hint yet (when available is false) */
  reason?: string;
  lean?: Side;
  strength?: "strong" | "lean" | "toss-up";
  p_up?: number;
  p_down?: number;
  p_lean?: number;
  gap?: number;
  sigma?: number;
  seconds_left?: number;
  /** P(side wins) minus that side's ask minus the taker fee; slippage is not included */
  edge_up?: number | null;
  edge_down?: number | null;
  /** the side with the highest edge: not always the side the round leans to (the likelier side is often the dear one) */
  best_side?: Side | null;
  best_edge?: number | null;
}

/** Buy switch + volatility guards. Off = no NEW buys in any stage; exits and settlement keep running. */
export interface BuyGuardState {
  buys_enabled: boolean;
  /** "gap_guard" | "trend_guard" | "manual" while buying is off */
  off_by: string | null;
  reason: string | null;
  since: string | null;
  /** When buying switches itself back on (UTC ISO). null while buying is on or auto-resume is off. */
  resume_at: string | null;
  /** The auto-resume wait after a guard trip, in minutes (0 = never switch back on by itself). */
  resume_minutes: number;
  gap_limit_usd: number;
  /** BTC minus the price to beat right now (signed), null without data */
  gap_now_usd: number | null;
  trend_limit_usd: number;
  trend_markets: number;
  /** BTC move over the last trend_markets windows (signed), null until enough history */
  trend_now_usd: number | null;
  disarmed: string[];
  telegram_enabled: boolean;
}

export interface Snapshot {
  server_time: string;
  bot: {
    status: "RUNNING" | "STOPPED";
    mode: Mode;
    /** one-tap / limits / sell now work (no kill switch, live unlocked); they do not need the bot started */
    manual_ready?: boolean;
    kill_switch: boolean;
    started_at: string | null;
    risk_halt: string | null;
  };
  market: MarketSnapshot | null;
  books: { up: BookSnapshot | null; down: BookSnapshot | null };
  strategy: StrategyState;
  account: AccountState;
  positions: PositionRow[];
  open_orders: OrderRow[];
  /** shares the operator can sell right now (live market, bot running) */
  sellable?: SellableHolding[];
  /** the limit sells of the live market (kept by the bot, never exchange orders) */
  limits?: LimitRow[];
  /** the limit buys of the live market (kept by the bot, one one-tap buy each when the ask falls to the limit) */
  buy_limits?: BuyLimitRow[];
  /** limits of the one-tap buy */
  tap?: { min_usdc: number; max_usdc: number; cooldown_ms: number; min_ask?: number };
  /** present only on the reply to a one-tap buy */
  tap_buy?: { status: string; side: string; filled_size: number; avg_price: number | null };
  /** present only on the reply to a "sell all": which stages went through and which could not be sold */
  manual_sell_all?: {
    sold: Array<{ status: string; side: string; filled_size: number }>;
    failed: Array<{ status: string; side: string; message: string }>;
  };
  last_order: LastOrder | null;
  market_data: {
    connected: boolean;
    reconnects: number;
    last_message_ms: number | null;
    last_error: string | null;
  };
  btc?: BtcState;
  hint?: DirectionHint;
  /** Auto Trade (own page): compact live state, absent on an old backend */
  autotrade?: AutoTradeCompact;
  buy_guard?: BuyGuardState;
  live: LiveReadiness;
  config: Record<string, number | string | boolean | null>;
}

export interface Analytics {
  mode: Mode;
  total_trades: number;
  closed_trades: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  total_pnl: number;
  realized_pnl: number;
  unrealized_pnl: number;
  avg_entry_price: number | null;
  fees_paid: number;
  volume_usdc: number;
  /** the Auto Trade share of the numbers above (closed positions); absent on an old backend */
  autotrade?: {
    closed_trades: number;
    wins: number;
    losses: number;
    win_rate: number | null;
    realized_pnl: number;
  };
}

export interface TriggerRow {
  id: number;
  market_id: string;
  side: Side;
  best_ask: number;
  ask_size: number | null;
  remaining_seconds: number;
  threshold: number;
  triggered: boolean;
  decision: string;
  reason: string;
  created_at: string;
}

export interface LogRow {
  id?: number;
  level: string;
  category: string;
  message: string;
  payload?: Record<string, unknown> | null;
  mode?: string | null;
  created_at: string;
}

export interface SettingsState {
  stage1_threshold: number;
  stage1_seconds: number;
  stage1_max_ask: number;
  stage1_block_ask: number;
  stage2_block_ask: number;
  stage3_block_ask: number;
  stage1_enabled: boolean;
  stage2_enabled: boolean;
  stage3_enabled: boolean;
  stage2_seconds: number;
  stage2_threshold: number;
  stage3_seconds: number;
  stage3_threshold: number;
  max_execution_price: number;
  trade_amount_usdc: number;
  max_daily_loss: number;
  daily_profit_target: number;
  stale_data_max_age_ms: number;
  duplicate_policy: string;
  conflict_policy: string;
  paper_slippage_bps: number;
  paper_fee_rate: number;
  max_trades_per_day: number;
  max_open_positions: number;
  min_price_gap_usd: number;
  stage2_min_price_gap_usd: number;
  stage3_min_price_gap_usd: number;
  buy_guard_gap_usd: number;
  buy_guard_trend_usd: number;
  buy_guard_trend_markets: number;
  buy_guard_resume_minutes: number;
  stage0_enabled: boolean;
  stage0_start_seconds: number;
  stage0_end_seconds: number;
  stage0_min_ask: number;
  stage0_max_ask: number;
  stage0_early_max_ask: number;
  stage0_block_ask: number;
  stage0_min_price_gap_usd: number;
  stage0_high_min_price_gap_usd: number;
  stage0_mid_from_ask: number;
  stage0_high_from_ask: number;
  stage0_take_profit_pct_low: number;
  stage0_take_profit_pct_mid: number;
  stage0_take_profit_pct_high: number;
  stage0_sell_cap_price: number;
  stage1_sell_enabled: boolean;
  stage1_sell_max_buy: number;
  stage1_take_profit_pct: number;
  stage1_sell_price_high: number;
  stage2_sell_enabled: boolean;
  stage2_sell_price: number;
  stage0_stop_loss_pct: number;
  stage1_stop_loss_pct: number;
  stage2_stop_loss_pct: number;
  stage3_stop_loss_pct: number;
  stage0_high_buy_price: number;
  stage0_high_buy_stop_loss_pct: number;
  stage0_high_buy_after_pct: number;
  paper_fill_ratio: number;
  paper_fee_exponent: number;
  paper_starting_balance: number;
  live_trading_enabled: boolean;
  geo_verified: boolean;
}

// ---------------------------------------------------------------- Auto Trade

export type AutoTradeStatus =
  | "STOPPED"
  | "STOPPED_POSITION_OPEN"
  | "WAITING_FOR_WINDOW"
  | "ARMED"
  | "IN_POSITION"
  | "BLOCKED";

export interface AutoTradePosition {
  side: Side;
  shares: number;
  entry_price: number;
  bid: number | null;
  pnl: number | null;
  target: number;
  pending: boolean;
}

/** The `autotrade` object of the WebSocket push and the core of GET /api/autotrade/state. */
export interface AutoTradeCompact {
  running: boolean;
  mode: Mode;
  status: AutoTradeStatus;
  reason: string | null;
  side: Side | null;
  market_id: string | null;
  seconds_left: number | null;
  window_seconds: number;
  in_window: boolean;
  next_min_ask: number;
  max_ask: number;
  cycle: number;
  entries: number;
  position: AutoTradePosition | null;
  last_error: string | null;
}

export interface AutoTradeSideMetrics {
  ask: number | null;
  bid: number | null;
  spread: number | null;
  path: number;
  er: number;
  swings: number;
  z: number | null;
  z_gap_needed?: number | null;
  gap: number | null;
  gap_trend: number | null;
  sigma_ratio: number | null;
  crash_blocked_s: number;
  jump_blocked_s: number;
  flip_blocked_s: number;
  history_s: number;
  vetoes: string[];
  reason: string;
}

export interface AutoTradeState extends AutoTradeCompact {
  quotes: Record<Side, { ask: number | null; bid: number | null }>;
  guards: Partial<Record<Side, AutoTradeSideMetrics>>;
}

export interface AutoTradeDecision {
  time: string;
  reason: string;
  side: Side | null;
  ask: number | null;
}

export interface AutoTradeTradeRow {
  id: number;
  time: string;
  market_id: string;
  side: Side;
  action: "BUY" | "SELL";
  price: number | null;
  shares: number;
  result: "WIN" | "LOSS" | null;
  pnl: number | null;
}

export interface AutoTradeStats {
  trades: number;
  closed: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  pnl: number;
}

export interface AutoTradeTrades {
  mode: Mode;
  history: AutoTradeTradeRow[];
  today: AutoTradeStats;
  all_time: AutoTradeStats;
  markets: Array<{ market_id: string; cycles: number; pnl: number }>;
}

/** GET /api/autotrade/settings (every number is a setting; feature_log_file is server-side only). */
export interface AutoTradeSettings {
  window_seconds: number;
  min_seconds_left: number;
  entry_min_ask: number;
  reentry_min_ask: number;
  max_ask: number;
  sell_price: number;
  trade_amount_usdc: number;
  stop_loss_pct: number;
  max_entries_per_market: number;
  max_daily_loss: number;
  daily_profit_target: number;
  min_gap_usd: number;
  min_history_seconds: number;
  gap_trend_guard_enabled: boolean;
  gap_trend_lookback_seconds: number;
  gap_trend_min_move_usd: number;
  crash_guard_enabled: boolean;
  crash_lookback_seconds: number;
  crash_drop: number;
  crash_cooldown_seconds: number;
  flip_guard_enabled: boolean;
  flip_lookback_seconds: number;
  flip_other_side_min: number;
  flip_cooldown_seconds: number;
  chop_guard_enabled: boolean;
  chop_window_seconds: number;
  chop_min_move: number;
  chop_max_swings: number;
  chop_min_path: number;
  chop_max_er: number;
  calm_seconds: number;
  calm_range: number;
  max_spread: number;
  min_z: number;
  vol_short_seconds: number;
  vol_long_seconds: number;
  vol_spike_ratio: number;
  jump_guard_enabled: boolean;
  jump_lookback_seconds: number;
  jump_min_move: number;
  jump_z: number;
}
