import type {
  Analytics,
  AutoTradeDecision,
  AutoTradeSettings,
  AutoTradeState,
  AutoTradeTrades,
  LogRow,
  Mode,
  OrderRow,
  PositionRow,
  SettingsState,
  Side,
  Snapshot,
  TriggerRow,
} from "./types";

/** Optional API_TOKEN, stored once in the browser: localStorage.setItem("polybot_api_token", "...") */
export function apiToken(): string {
  try {
    return window.localStorage.getItem("polybot_api_token") ?? "";
  } catch {
    return "";
  }
}

export const UNAUTHORIZED_EVENT = "polybot:unauthorized";

export interface AuthStatus {
  auth_required: boolean;
  authenticated: boolean;
  username: string | null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = apiToken();
  const response = await fetch(path, {
    credentials: "same-origin",
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { "X-API-Key": token } : {}),
      ...(init?.headers ?? {}),
    },
  });
  if (response.status === 401 && !path.startsWith("/api/auth/")) {
    // the session expired or was revoked: send the dashboard back to the login page
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* keep status text */
    }
    throw new Error(detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  authMe: () => request<AuthStatus>("/api/auth/me"),
  login: (username: string, password: string) =>
    request<AuthStatus>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => request<AuthStatus>("/api/auth/logout", { method: "POST" }),

  state: () => request<Snapshot>("/api/state"),
  health: () => request<Record<string, unknown>>("/api/health"),
  /** Recent Chainlink BTC ticks the server has seen, [timestamp ms, price] oldest first (about 2 hours). */
  btcTicks: () => request<{ ticks: [number, number][] }>("/api/btc/ticks"),

  start: (confirmLive = false, phrase = "") =>
    request<Snapshot>("/api/bot/start", {
      method: "POST",
      body: JSON.stringify({ confirm_live: confirmLive, confirmation_phrase: phrase }),
    }),
  stop: () => request<Snapshot>("/api/bot/stop", { method: "POST" }),
  switchMode: (mode: Mode, confirmLive = false, phrase = "") =>
    request<Snapshot>("/api/mode", {
      method: "POST",
      body: JSON.stringify({ mode, confirm_live: confirmLive, confirmation_phrase: phrase }),
    }),
  /** Instant "sell now" for the shares one stage holds on one side of a market (no confirmation step). */
  sellNow: (marketId: string, side: Side, stage: number) =>
    request<Snapshot>("/api/orders/sell", {
      method: "POST",
      body: JSON.stringify({ market_id: marketId, side, stage }),
    }),
  /** One-tap buy: one market buy of `amount` USDC. `requestId` makes a retried request buy only once. */
  tapBuy: (marketId: string, side: Side, amount: number, requestId: string, minAsk?: number) =>
    request<Snapshot>("/api/orders/tap-buy", {
      method: "POST",
      // minAsk = the owner's lowest share price (One-tap settings); the server refuses a cheaper side
      body: JSON.stringify({ market_id: marketId, side, amount, request_id: requestId, min_ask: minAsk }),
    }),
  /**
   * Instant "sell all" at the market (no confirmation step): scope "stages" (default) sells the strategy stages 0-3
   * and never the one-tap shares; scope "tap" ("Sell all tap") sells the one-tap shares only.
   */
  sellAll: (marketId: string, scope: "stages" | "tap" = "stages") =>
    request<Snapshot>("/api/orders/sell-all", {
      method: "POST",
      body: JSON.stringify({ market_id: marketId, scope }),
    }),
  /**
   * Set / change a limit sell: once the best bid reaches `price` (0.01 to 0.99) the bot sells what that stage holds,
   * at the market and never below the limit. The limit lives in the bot, not on the exchange, so it can be set before
   * the shares exist (one-tap) and removed at any time.
   */
  setLimit: (marketId: string, side: Side, stage: number, price: number) =>
    request<Snapshot>("/api/orders/limit", {
      method: "POST",
      body: JSON.stringify({ market_id: marketId, side, stage, price }),
    }),
  /** Remove a limit sell (there is no exchange order to cancel). */
  cancelLimit: (marketId: string, side: Side, stage: number) =>
    request<Snapshot>("/api/orders/limit/cancel", {
      method: "POST",
      body: JSON.stringify({ market_id: marketId, side, stage }),
    }),
  /**
   * Set / change a limit buy: once the best ask is at or below `price` (0.01 to 0.99) the bot buys `amount` USDC of
   * `side` at the market (one one-tap buy, never above the limit). Kept in the bot, not on the exchange.
   */
  setBuyLimit: (marketId: string, side: Side, price: number, amount: number) =>
    request<Snapshot>("/api/orders/limit-buy", {
      method: "POST",
      body: JSON.stringify({ market_id: marketId, side, price, amount }),
    }),
  /** Remove a limit buy (there is no exchange order to cancel). */
  cancelBuyLimit: (marketId: string, side: Side) =>
    request<Snapshot>("/api/orders/limit-buy/cancel", {
      method: "POST",
      body: JSON.stringify({ market_id: marketId, side }),
    }),
  /** Turn NEW buys on/off (all stages). Exits, settlement and market data keep running. */
  setBuys: (enabled: boolean) =>
    request<Snapshot>("/api/buys", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    }),
  killSwitch: (active: boolean) =>
    request<Snapshot>("/api/kill-switch", {
      method: "POST",
      body: JSON.stringify({ active }),
    }),

  settings: () => request<SettingsState>("/api/settings"),
  patchSettings: (changes: Partial<SettingsState>) =>
    request<SettingsState>("/api/settings", {
      method: "PATCH",
      body: JSON.stringify(changes),
    }),

  resetSettings: () => request<SettingsState>("/api/settings/reset", { method: "POST" }),

  orders: (mode: Mode, limit = 100) =>
    request<OrderRow[]>(`/api/orders?mode=${mode}&limit=${limit}`),
  positions: (mode: Mode, limit = 100) =>
    request<PositionRow[]>(`/api/positions?mode=${mode}&limit=${limit}`),
  analytics: (mode: Mode) => request<Analytics>(`/api/analytics?mode=${mode}`),
  triggers: (limit = 100) => request<TriggerRow[]>(`/api/triggers?limit=${limit}`),
  logs: (limit = 200) => request<LogRow[]>(`/api/logs?limit=${limit}`),
  resetPaper: (balance: number) =>
    request<Snapshot>("/api/paper/reset", {
      method: "POST",
      body: JSON.stringify({ balance, confirm: true }),
    }),
  clearOrders: () =>
    request<Snapshot>("/api/orders/clear", {
      method: "POST",
      body: JSON.stringify({ confirm: true }),
    }),
  resetDaily: () =>
    request<Snapshot>("/api/daily/reset", {
      method: "POST",
      body: JSON.stringify({ confirm: true }),
    }),
  resetServer: (confirmationPhrase: string) =>
    request<Snapshot>("/api/server/reset", {
      method: "POST",
      body: JSON.stringify({ confirm: true, confirmation_phrase: confirmationPhrase }),
    }),
  validateLive: () =>
    request<{ ok: boolean; balance: number; allowance: number | null }>("/api/live/validate", {
      method: "POST",
    }),

  /** Auto Trade: its own system with its own Start / Stop (never touches the main bot's). */
  autotrade: {
    state: () => request<AutoTradeState>("/api/autotrade/state"),
    settings: () => request<AutoTradeSettings>("/api/autotrade/settings"),
    patchSettings: (changes: Partial<AutoTradeSettings>) =>
      request<AutoTradeSettings>("/api/autotrade/settings", { method: "PATCH", body: JSON.stringify(changes) }),
    resetSettings: () => request<AutoTradeSettings>("/api/autotrade/settings/reset", { method: "POST" }),
    start: (confirmLive = false, phrase = "") =>
      request<AutoTradeState>("/api/autotrade/start", {
        method: "POST",
        body: JSON.stringify({ confirm_live: confirmLive, confirmation_phrase: phrase }),
      }),
    stop: () => request<AutoTradeState>("/api/autotrade/stop", { method: "POST" }),
    sellAll: () => request<AutoTradeState>("/api/autotrade/sell-all", { method: "POST" }),
    resetDaily: () =>
      request<AutoTradeState>("/api/autotrade/daily/reset", { method: "POST", body: JSON.stringify({ confirm: true }) }),
    trades: (mode: Mode, limit = 100) => request<AutoTradeTrades>(`/api/autotrade/trades?mode=${mode}&limit=${limit}`),
    decisions: () => request<AutoTradeDecision[]>("/api/autotrade/decisions"),
  },
};
