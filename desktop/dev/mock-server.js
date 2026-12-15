'use strict';
/**
 * A tiny fake Polybot backend, to try the desktop window without the real bot:
 *   node dev/mock-server.js            (port 8000, or PORT=...; MOCK_TOKEN=secret to require a token; MOCK_LIVE=1 for LIVE mode)
 * Then start the app and point it at http://127.0.0.1:8000. It speaks the same endpoints the window uses.
 */
const http = require('http');
const { WebSocketServer } = require('ws');

const PORT = Number(process.env.PORT || 8000);
const TOKEN = process.env.MOCK_TOKEN || '';
const LIVE = process.env.MOCK_LIVE === '1';
const DURATION = 300;

let endMs = Date.now() + 179 * 1000;
let priceToBeat = 47863.76;
let price = 47884.29;
let upAsk = 0.55;
let account = { mode: LIVE ? 'live' : 'paper', balance: 2.15, starting_balance: 1.33, realized_pnl: 0.82, unrealized_pnl: 0, daily_pnl: 0.82, trades_today: 0 };
let marketNo = 1;
const ticks = [];
for (let i = 120; i > 0; i--) ticks.push([Date.now() - i * 1000, priceToBeat + 5 + Math.sin(i / 9) * 4]);

const q = (v) => Math.round(v * 100) / 100;

// ---- Auto Trade mock: own run state, one slot, a decision feed (same JSON as GET /api/autotrade/*) ----
const AT_WINDOW = 100;
let at = { running: false, position: null, decisions: [], cycle: 0, entries: 0, lastError: null };
const atDecide = (reason, side, ask) => {
  const last = at.decisions[0];
  if (last && last.reason === reason && last.side === (side || null)) return; // one row per change
  at.decisions.unshift({ time: new Date().toISOString(), reason, side: side || null, ask: ask == null ? null : ask });
  at.decisions.length = Math.min(at.decisions.length, 50);
};
function atCompact() {
  const rem = Math.max(0, (endMs - Date.now()) / 1000);
  const inWindow = rem <= AT_WINDOW && rem > 0;
  const pos = at.position;
  let status = 'STOPPED';
  if (!at.running) status = pos ? 'STOPPED_POSITION_OPEN' : 'STOPPED';
  else status = pos ? 'IN_POSITION' : inWindow ? 'ARMED' : 'WAITING_FOR_WINDOW';
  const bid = pos ? q((pos.side === 'UP' ? upAsk : q(1 - upAsk + 0.01)) - 0.01) : null;
  return {
    running: at.running, mode: account.mode, status, reason: null, side: pos ? pos.side : null,
    market_id: 'mock-' + marketNo, seconds_left: rem, window_seconds: AT_WINDOW, in_window: inWindow,
    next_min_ask: at.cycle > 0 ? 0.87 : 0.9, max_ask: 0.94, cycle: at.cycle, entries: at.entries,
    position: pos ? { side: pos.side, shares: pos.shares, entry_price: pos.entry, bid, pnl: bid == null ? null : q((bid - pos.entry) * pos.shares), target: 0.98, pending: false } : null,
    last_error: at.lastError,
  };
}
function atStep() {
  if (!at.running || at.position) return;
  const rem = Math.max(0, (endMs - Date.now()) / 1000);
  if (rem > AT_WINDOW || rem <= 0) return atDecide('OUTSIDE_WINDOW');
  atDecide('OK_BUY', 'UP', upAsk);
  at.position = { side: 'UP', shares: q(2 / upAsk), entry: upAsk };
  at.entries += 1;
  at.cycle += 1;
}

function snapshot(extra) {
  const rem = Math.max(0, (endMs - Date.now()) / 1000);
  const dAsk = q(1 - upAsk + 0.01);
  return Object.assign(
    {
      server_time: new Date().toISOString(),
      bot: { status: 'RUNNING', mode: account.mode, manual_ready: true, kill_switch: false, started_at: null, risk_halt: null },
      market: {
        market_id: 'mock-' + marketNo, slug: 'btc-updown-5m', event_slug: 'btc-updown-5m',
        window_start: new Date(endMs - DURATION * 1000).toISOString(), window_end: new Date(endMs).toISOString(),
        remaining_seconds: rem, duration_seconds: DURATION, up_token_id: 'u', down_token_id: 'd', status: 'open',
      },
      books: {
        up: { best_bid: q(upAsk - 0.01), best_ask: upAsk, side: 'UP' },
        down: { best_bid: q(dAsk - 0.01), best_ask: dAsk, side: 'DOWN' },
      },
      strategy: {
        in_window: true, remaining_seconds: rem, up_armed: false, down_armed: false,
        stage0_enabled: true, stage0_start_seconds: 200, stage0_end_seconds: 100,
        stage1_enabled: true, stage1_seconds: 90, stage2_enabled: true, stage2_seconds: 45, stage3_enabled: true, stage3_seconds: 20,
      },
      account,
      positions: [],
      tap: { min_usdc: 1, max_usdc: 100, cooldown_ms: 1000, min_ask: 0.4 },
      autotrade: atCompact(),
      btc: { price, price_to_beat: priceToBeat, diff: q(price - priceToBeat), age_ms: 2000, stale: false, connected: true, enabled: true, last_error: null },
    },
    extra || {},
  );
}

function tick() {
  return {
    server_time_ms: Date.now(),
    remaining_seconds: Math.max(0, (endMs - Date.now()) / 1000),
    books: snapshot().books,
    strategy: { in_window: true, remaining_seconds: Math.max(0, (endMs - Date.now()) / 1000), up_ask: upAsk, down_ask: q(1 - upAsk + 0.01), up_armed: false, down_armed: false },
  };
}

const authed = (req, url) => !TOKEN || req.headers['x-api-key'] === TOKEN || url.searchParams.get('token') === TOKEN;

const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://x');
  const send = (code, body) => {
    res.writeHead(code, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(body));
  };
  if (url.pathname === '/healthz') return send(200, { ok: true });
  if (url.pathname === '/api/health') return send(200, { ok: true, mock: true });
  if (!authed(req, url)) return send(401, { detail: 'Authentication required' });
  if (url.pathname === '/api/state') return send(200, snapshot());
  if (url.pathname === '/api/btc/ticks') return send(200, { ticks });
  if (url.pathname === '/api/orders/tap-buy' && req.method === 'POST') {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      const b = JSON.parse(body || '{}');
      const ask = b.side === 'UP' ? upAsk : q(1 - upAsk + 0.01);
      if (ask < (b.min_ask || 0.4)) return send(400, { detail: 'That side is priced under your lowest share price.' });
      console.log(`tap-buy ${b.side} $${b.amount} @ ${ask} (request ${b.request_id})`);
      account = Object.assign({}, account, { balance: q(account.balance - b.amount), trades_today: account.trades_today + 1 });
      send(200, snapshot({ tap_buy: { status: 'filled', side: b.side, filled_size: b.amount / ask, avg_price: ask } }));
    });
    return;
  }
  if (url.pathname === '/api/autotrade/state' && req.method === 'GET') return send(200, atCompact());
  if (url.pathname === '/api/autotrade/decisions' && req.method === 'GET') return send(200, at.decisions);
  if (url.pathname === '/api/autotrade/start' && req.method === 'POST') {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      const b = JSON.parse(body || '{}');
      if (LIVE && !(b.confirm_live && b.confirmation_phrase)) return send(400, { detail: 'Live mode needs the confirmation phrase.' });
      at.running = true;
      atStep();
      send(200, atCompact());
    });
    return;
  }
  if (url.pathname === '/api/autotrade/stop' && req.method === 'POST') {
    at.running = false; // an open position stays: it is still managed
    atDecide('AUTOTRADE_STOPPED');
    return send(200, atCompact());
  }
  if (url.pathname === '/api/autotrade/sell-all' && req.method === 'POST') {
    if (!at.position) return send(200, atCompact());
    console.log(`autotrade sell ${at.position.side}`);
    at.position = null;
    atDecide('TAKE_PROFIT');
    return send(200, atCompact());
  }
  // test hook (mock only): jump the market clock, e.g. POST /mock/seek?s=60 puts the market 60 s from its end
  if (url.pathname === '/mock/seek' && req.method === 'POST') {
    endMs = Date.now() + Number(url.searchParams.get('s') || 60) * 1000;
    atStep();
    return send(200, { ok: true });
  }
  send(404, { detail: 'Not found' });
});

const wss = new WebSocketServer({ server, path: '/api/ws' });
wss.on('connection', (ws, req) => {
  const url = new URL(req.url, 'http://x');
  if (!authed(req, url)) return ws.close(1008);
  ws.send(JSON.stringify({ type: 'state', data: snapshot() }));
});

setInterval(() => {
  upAsk = Math.min(0.9, Math.max(0.1, q(upAsk + (Math.random() - 0.5) * 0.02)));
  price = q(price + (Math.random() - 0.48) * 4);
  if (Date.now() >= endMs) {
    endMs = Date.now() + DURATION * 1000;
    marketNo += 1;
    priceToBeat = price;
  }
  ticks.push([Date.now(), price]);
  atStep();
  const state = JSON.stringify({ type: 'state', data: snapshot() });
  const t = JSON.stringify({ type: 'tick', data: tick() });
  wss.clients.forEach((c) => {
    if (c.readyState === 1) c.send(Math.random() < 0.5 ? state : t);
  });
}, 500);

server.listen(PORT, '127.0.0.1', () => console.log(`mock bot on http://127.0.0.1:${PORT}${TOKEN ? ' (token required)' : ''}${LIVE ? ' [LIVE look]' : ''}`));
