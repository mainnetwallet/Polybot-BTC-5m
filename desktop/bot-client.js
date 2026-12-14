'use strict';
/**
 * Talks to the Polybot backend from the Electron main process: REST (keep-alive) and the live WebSocket.
 * Requests made here carry no Origin header, which the backend treats as "not a browser" (same as the Android app).
 * No Electron imports: this file also runs under plain Node (see dev/selftest.js).
 */
const http = require('http');
const https = require('https');
const crypto = require('crypto');
const { EventEmitter } = require('events');
const WebSocket = require('ws');

const TAP_LOCK_MS = 1000; // a second tap within a second is ignored (the server keeps the same rule)
const AUTO_LOCK_MS = 1000; // Auto Trade buttons: a second click within a second is ignored
const STALE_AFTER_MS = 20000; // the server pushes twice a second: silence this long means a dead link
const OFFLINE_AFTER_ATTEMPTS = 4;

function normalizeBase(input) {
  let s = String(input || '').trim();
  if (!s) return '';
  if (/^\d{2,5}$/.test(s)) s = 'http://127.0.0.1:' + s;
  if (!/^https?:\/\//i.test(s)) {
    const isPrivate = /^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/i.test(s);
    s = (isPrivate ? 'http://' : 'https://') + s;
  }
  return s.replace(/\/+$/, '');
}

function backoffMs(attempt) {
  return Math.min(500 * 2 ** Math.min(attempt, 5), 10000);
}

function apiError(kind, message, status) {
  const e = new Error(message);
  e.kind = kind;
  e.status = status;
  return e;
}

function extractDetail(text) {
  try {
    const body = JSON.parse(text);
    const d = body && body.detail;
    if (typeof d === 'string') return d;
    if (Array.isArray(d)) {
      const parts = d
        .map((i) => (i && i.msg ? (Array.isArray(i.loc) && i.loc.length ? `${i.loc[i.loc.length - 1]}: ${i.msg}` : i.msg) : null))
        .filter(Boolean);
      return parts.length ? parts.join('; ') : null;
    }
  } catch (_) {
    /* not JSON */
  }
  return null;
}

/** Keeps only what the small window draws, so every frame sent to the window stays tiny. */
function slim(s) {
  if (!s) return null;
  const st = s.strategy || {};
  const strategy = {};
  [
    'in_window', 'remaining_seconds', 'up_armed', 'down_armed',
    'stage0_enabled', 'stage1_enabled', 'stage2_enabled', 'stage3_enabled',
    'stage0_start_seconds', 'stage0_end_seconds', 'stage1_seconds', 'stage2_seconds', 'stage3_seconds',
  ].forEach((k) => {
    if (st[k] !== undefined) strategy[k] = st[k];
  });
  const book = (b) => (b ? { best_bid: b.best_bid, best_ask: b.best_ask } : null);
  const m = s.market;
  return {
    bot: s.bot
      ? { status: s.bot.status, mode: s.bot.mode, kill_switch: !!s.bot.kill_switch, manual_ready: s.bot.manual_ready }
      : null,
    market: m
      ? {
          market_id: m.market_id,
          window_start: m.window_start,
          remaining_seconds: m.remaining_seconds,
          duration_seconds: m.duration_seconds,
        }
      : null,
    books: { up: book(s.books && s.books.up), down: book(s.books && s.books.down) },
    strategy,
    account: s.account || null,
    btc: s.btc || null,
    hint: s.hint || null,
    tap: s.tap || null,
    autotrade: s.autotrade || null,
  };
}

/** Same rule as the phone app (domain/Merge.kt): a tick replaces the books and overlays the live strategy fields. */
function mergeTick(snapshot, tick) {
  if (!snapshot || !tick) return snapshot;
  const next = Object.assign({}, snapshot, { books: tick.books || snapshot.books });
  if (tick.hint) next.hint = tick.hint;
  if (tick.strategy) {
    next.strategy = Object.assign({}, snapshot.strategy);
    ['in_window', 'remaining_seconds', 'up_ask', 'down_ask', 'up_armed', 'down_armed', 'reason'].forEach((k) => {
      if (tick.strategy[k] !== undefined) next.strategy[k] = tick.strategy[k];
    });
  }
  if (snapshot.market && typeof tick.remaining_seconds === 'number') {
    next.market = Object.assign({}, snapshot.market, { remaining_seconds: tick.remaining_seconds });
  }
  return next;
}

class BotClient extends EventEmitter {
  /** @param {() => {url: string, token: string}} getConn */
  constructor(getConn) {
    super();
    this.getConn = getConn;
    this.httpAgent = new http.Agent({ keepAlive: true, maxSockets: 4 });
    this.httpsAgent = new https.Agent({ keepAlive: true, maxSockets: 4 });
    this.snapshot = null; // last FULL snapshot (merged with ticks)
    this.feed = 'idle'; // idle | connecting | live | reconnecting | offline | auth
    this.wanted = false;
    this.running = false;
    this.ws = null;
    this.tapBusy = false;
    this.tapLast = 0;
    this.autoBusy = false;
    this.autoLast = 0;
    this._wake = null;
  }

  base() {
    return normalizeBase(this.getConn().url);
  }

  token() {
    return String(this.getConn().token || '').trim();
  }

  _setFeed(state, detail) {
    this.feed = state;
    this.emit('feed', { state, detail: detail || '' });
  }

  _accept(snapshot) {
    this.snapshot = snapshot;
    this.emit('state', slim(snapshot));
  }

  // ---- REST ---------------------------------------------------------------------------------------------

  request(method, path, body, opts) {
    return this._once(method, path, body, opts, false).catch((err) => {
      // a kept-alive socket the server already closed: repeat once (a tap carries its request_id, so it buys once)
      if (err.retryable) return this._once(method, path, body, opts, true);
      throw err;
    });
  }

  _once(method, path, body, opts, retried) {
    const auth = !(opts && opts.auth === false);
    return new Promise((resolve, reject) => {
      const base = this.base();
      if (!base) return reject(apiError('config', 'Set the bot address in settings.'));
      let u;
      try {
        u = new URL(base + path);
      } catch (_) {
        return reject(apiError('config', 'The bot address is not valid.'));
      }
      const secure = u.protocol === 'https:';
      const data = body == null ? null : Buffer.from(JSON.stringify(body));
      const headers = { Accept: 'application/json' };
      if (data) {
        headers['Content-Type'] = 'application/json';
        headers['Content-Length'] = data.length;
      }
      const token = this.token();
      if (auth && token) headers['X-API-Key'] = token;
      const req = (secure ? https : http).request(
        {
          protocol: u.protocol,
          hostname: u.hostname,
          port: u.port || (secure ? 443 : 80),
          path: u.pathname + u.search,
          method,
          headers,
          agent: secure ? this.httpsAgent : this.httpAgent,
          timeout: 8000,
        },
        (res) => {
          const chunks = [];
          res.on('data', (c) => chunks.push(c));
          res.on('end', () => {
            const text = Buffer.concat(chunks).toString('utf8');
            const code = res.statusCode || 0;
            if (code >= 200 && code < 300) {
              if (code === 204) return resolve({});
              try {
                return resolve(JSON.parse(text));
              } catch (_) {
                return resolve(text);
              }
            }
            if (code === 401) return reject(apiError('auth', 'Wrong or missing API token (HTTP 401).', 401));
            reject(apiError('http', extractDetail(text) || `Request rejected (HTTP ${code}).`, code));
          });
        },
      );
      req.on('timeout', () => req.destroy(Object.assign(new Error('timeout'), { code: 'ETIMEDOUT' })));
      req.on('error', (e) => {
        const err = apiError('network', `Cannot reach the bot (${e.code || e.message}).`);
        err.retryable = !retried && !!req.reusedSocket && (e.code === 'ECONNRESET' || e.code === 'EPIPE');
        reject(err);
      });
      if (data) req.write(data);
      req.end();
    });
  }

  /**
   * One-tap buy. Fires straight away: the market id comes from the last snapshot already held here, so the
   * request is the only step between the click and the server. A second tap within a second is ignored.
   */
  async tapBuy({ side, amount, minAsk }) {
    const now = Date.now();
    if (this.tapBusy || now - this.tapLast < TAP_LOCK_MS) return { ok: false, error: 'ignored' };
    const marketId = this.snapshot && this.snapshot.market && this.snapshot.market.market_id;
    if (!marketId) return { ok: false, error: 'There is no live market right now.' };
    this.tapBusy = true;
    this.tapLast = now;
    try {
      const next = await this.request('POST', '/api/orders/tap-buy', {
        market_id: marketId,
        side,
        amount,
        request_id: crypto.randomUUID(),
        min_ask: minAsk == null ? undefined : minAsk,
      });
      if (next && typeof next === 'object' && next.account) this._accept(next);
      return { ok: true, fill: (next && next.tap_buy) || null };
    } catch (e) {
      return { ok: false, error: e.message };
    } finally {
      this.tapBusy = false;
      this.tapLast = Date.now();
    }
  }

  // ---- Auto Trade (own Start / Stop, separate from the main bot) -----------------------------------------

  /** One Auto Trade action. Locked while one runs and for a second after it, so a double click sends one request. */
  async _auto(method, path, body) {
    const now = Date.now();
    if (this.autoBusy || now - this.autoLast < AUTO_LOCK_MS) return { ok: false, error: 'ignored' };
    this.autoBusy = true;
    try {
      const data = await this.request(method, path, body);
      // every action answers with the fresh Auto Trade state: show it at once instead of waiting for the next frame
      if (data && typeof data === 'object' && typeof data.running === 'boolean' && this.snapshot) {
        this._accept(Object.assign({}, this.snapshot, { autotrade: data }));
      }
      return { ok: true };
    } catch (e) {
      return { ok: false, error: e.message };
    } finally {
      this.autoBusy = false;
      this.autoLast = Date.now();
    }
  }

  /** @param {string} phrase the live confirmation phrase (empty in paper mode) */
  autoStart(phrase) {
    const p = String(phrase || '').trim();
    return this._auto('POST', '/api/autotrade/start', { confirm_live: p.length > 0, confirmation_phrase: p });
  }

  autoStop() {
    return this._auto('POST', '/api/autotrade/stop', {});
  }

  autoSell() {
    return this._auto('POST', '/api/autotrade/sell-all', {});
  }

  /** The recent decision feed, newest first. Read only, so it has no lock. */
  async autoDecisions() {
    try {
      const list = await this.request('GET', '/api/autotrade/decisions');
      return { ok: true, decisions: Array.isArray(list) ? list : [] };
    } catch (e) {
      return { ok: false, error: e.message, decisions: [] };
    }
  }

  // ---- live feed ----------------------------------------------------------------------------------------

  start() {
    this.wanted = true;
    if (this.running) return;
    this.running = true;
    this._warm = setInterval(() => {
      // uvicorn closes an idle connection after 5 s: a tiny request every 3 s keeps the tap's connection open
      if (this.feed === 'live') this.request('GET', '/healthz', null, { auth: false }).catch(() => {});
    }, 3000);
    this._loop().finally(() => {
      this.running = false;
    });
  }

  stop() {
    this.wanted = false;
    clearInterval(this._warm);
    if (this.ws) {
      try {
        this.ws.terminate();
      } catch (_) {
        /* ignore */
      }
    }
    if (this._wake) this._wake();
    this._setFeed('idle');
  }

  restart() {
    this.stop();
    this.snapshot = null;
    // let the old loop finish before starting a new one
    const go = () => (this.running ? setTimeout(go, 20) : this.start());
    go();
  }

  async _loop() {
    let attempt = 0;
    while (this.wanted) {
      if (!this.base()) {
        this._setFeed('idle', 'Set the bot address in settings.');
        return;
      }
      this._setFeed(attempt === 0 ? 'connecting' : attempt < OFFLINE_AFTER_ATTEMPTS ? 'reconnecting' : 'offline');
      const outcome = await this._connectOnce();
      if (!this.wanted) break;
      if (outcome.authFailed) {
        this._setFeed('auth', 'Wrong or missing API token.');
        return;
      }
      attempt = outcome.opened ? 1 : attempt + 1;
      this._setFeed(attempt < OFFLINE_AFTER_ATTEMPTS ? 'reconnecting' : 'offline');
      await new Promise((resolve) => {
        const t = setTimeout(resolve, backoffMs(attempt - 1));
        this._wake = () => {
          clearTimeout(t);
          resolve();
        };
      });
      this._wake = null;
    }
  }

  _connectOnce() {
    return new Promise((resolve) => {
      const token = this.token();
      const url = this.base().replace(/^http/i, 'ws') + '/api/ws' + (token ? `?token=${encodeURIComponent(token)}` : '');
      let opened = false;
      let finished = false;
      let lastMessage = Date.now();
      let ws;
      const done = (authFailed) => {
        if (finished) return;
        finished = true;
        clearInterval(watchdog);
        try {
          ws && ws.terminate();
        } catch (_) {
          /* ignore */
        }
        if (this.ws === ws) this.ws = null;
        resolve({ opened, authFailed: !!authFailed });
      };
      const watchdog = setInterval(() => {
        if (opened && Date.now() - lastMessage > STALE_AFTER_MS) done(false);
      }, 3000);
      try {
        ws = new WebSocket(url, { handshakeTimeout: 8000, perMessageDeflate: false });
      } catch (_) {
        return done(false);
      }
      this.ws = ws;
      ws.on('open', () => {
        opened = true;
        lastMessage = Date.now();
        this._setFeed('live');
        this._loadTicks();
      });
      ws.on('message', (raw) => {
        lastMessage = Date.now();
        let msg;
        try {
          msg = JSON.parse(raw.toString());
        } catch (_) {
          return; // a malformed frame must never kill the feed
        }
        if (!msg || !msg.data) return;
        if (msg.type === 'state') this._accept(msg.data);
        else if (msg.type === 'tick' && this.snapshot) this._accept(mergeTick(this.snapshot, msg.data));
      });
      ws.on('close', (code) => done(code === 1008));
      ws.on('unexpected-response', (_req, res) => done(res.statusCode === 401 || res.statusCode === 403));
      ws.on('error', () => done(false));
    });
  }

  async _loadTicks() {
    try {
      const r = await this.request('GET', '/api/btc/ticks');
      if (r && Array.isArray(r.ticks)) this.emit('ticks', r.ticks);
    } catch (_) {
      /* the chart then just starts from now */
    }
  }
}

module.exports = { BotClient, normalizeBase, slim, mergeTick, backoffMs, extractDetail };
