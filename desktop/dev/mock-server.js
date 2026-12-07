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
  const state = JSON.stringify({ type: 'state', data: snapshot() });
  const t = JSON.stringify({ type: 'tick', data: tick() });
  wss.clients.forEach((c) => {
    if (c.readyState === 1) c.send(Math.random() < 0.5 ? state : t);
  });
}, 500);

server.listen(PORT, '127.0.0.1', () => console.log(`mock bot on http://127.0.0.1:${PORT}${TOKEN ? ' (token required)' : ''}${LIVE ? ' [LIVE look]' : ''}`));
