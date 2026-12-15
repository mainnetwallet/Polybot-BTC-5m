'use strict';
/* One-tap window: the phone app's hero card + one-tap buy card (android ui/overview/OverviewCards.kt, TapBuyCard.kt).
   The DOM is built once in index.html and only updated in place, so a click is never lost to a redraw. */

const $ = (id) => document.getElementById(id);
const bridge = window.polybot;

const COLORS = { up: '#34D17A', down: '#FF6B6B', warn: '#FFB84D', primary: '#5AB0FF', on: '#E6EBF5', muted: '#9AA8C0' };
const RING = { wait: '#A78BFA', 0: '#60A5FA', 1: '#22D3EE', 2: '#F472B6', 3: '#FF7043' };
const TAP_MIN_ASK_DEFAULT = 0.4; // a side priced under this cannot be bought with a tap (the server refuses it too)
const TAP_LOCK_MS = 1000; // the buttons lock for a second after every tap
const RING_LEN = 2 * Math.PI * 46.5;

// ---- formatting (mirrors android ui/Format.kt) ---------------------------------------------------------

const ok = (v) => typeof v === 'number' && Number.isFinite(v);
const group = (v, d) => v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const usd = (v, d = 2) => (ok(v) ? (v < 0 ? '-' : '') + '$' + Math.abs(v).toFixed(d) : '—');
const usdGrouped = (v, d = 2) => (ok(v) ? (v < 0 ? '-$' : '$') + group(Math.abs(v), d) : '—');
const signedUsd = (v, d = 2) => (ok(v) ? (v > 0 ? '+' : v < 0 ? '-' : '') + '$' + Math.abs(v).toFixed(d) : '—');
const cents = (v, d = 1) => (ok(v) ? (v * 100).toFixed(d) + '¢' : '—');
const num = (v, d = 2) => (ok(v) ? v.toFixed(d) : '—');
const clockText = (sec) => {
  const whole = Math.ceil(Math.max(0, sec));
  return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
};
const pnlColor = (v) => (ok(v) && v > 0 ? COLORS.up : ok(v) && v < 0 ? COLORS.down : COLORS.on);
const tapMoney = (a) => (a === Math.floor(a) ? '$' + a : usd(a, 2));
const centsText = (price) => {
  const c = Math.round(price * 1000) / 10;
  return String(c); // 0.4 -> "40", 0.375 -> "37.5": the lowest share price is edited in cents
};
function tapWin(amount, ask) {
  if (!ok(ask) || ask <= 0) return 'win —';
  const win = amount / ask;
  return 'win ' + (win >= 1000 ? usdGrouped(win, 0) : usd(win, win >= 100 ? 0 : 2));
}

// ---- stage logic (mirrors android domain/RingStage.kt) --------------------------------------------------

const stageEnabled = (s, n) => !!s['stage' + n + '_enabled'];
const stageStart = (s, n) => (n === 0 ? s.stage0_start_seconds : n === 1 ? s.stage1_seconds : n === 2 ? s.stage2_seconds : s.stage3_seconds);
function stageEnd(s, n) {
  if (n === 0) return s.stage0_end_seconds;
  for (let k = n + 1; k <= 3; k++) if (stageEnabled(s, k)) return stageStart(s, k);
  return 0;
}
const stageOpen = (n, left, s) => stageEnabled(s, n) && left > stageEnd(s, n) && left <= stageStart(s, n);
function ringStage(inWindow, remaining, s) {
  if (remaining == null) return inWindow ? 1 : null;
  for (const n of [3, 2, 0, 1]) if (stageOpen(n, remaining, s)) return n;
  return null;
}

// ---- state ---------------------------------------------------------------------------------------------

let cfg = null;
let snap = null; // the slim snapshot from the main process
let feed = { state: 'connecting', detail: '' };
let endLocalMs = null; // local time at which the market ends (follows the server's countdown)
let seed = []; // BTC ticks the server already had, [ms, price]
let history = []; // [ms, price] of the current market window
let histMarket = null;
let lastPush = 0;
let selectedSide = null; // only the selected side can buy; null (the start) = every buy button is off
let tapLocked = false;
let busyKey = null;
let lastEnded = true;
const lastAsk = { UP: null, DOWN: null };
const flashTimer = {};
let view = 'tap'; // 'tap' (one-tap buy) or 'auto' (Auto Trade)
let autoFeed = []; // recent Auto Trade decisions, newest first
let autoBusyNow = false;
let autoStartArmedUntil = 0; // first Start click arms for 4 s, the second one starts
let autoPhraseNeeded = false;
const REASON_TEXT = {
  AUTOTRADE_STOPPED: 'Auto Trade is stopped',
  KILL_SWITCH: 'Kill switch is on',
  BUY_GUARD_OFF: 'Buy guard (BTC volatility) is blocking buys',
  DAILY_LIMIT: 'Daily loss limit reached',
  STALE_BOOK: 'Order book data is stale',
  OUTSIDE_WINDOW: 'Outside the entry window',
  SLOT_BUSY: 'A position is already open',
  ASK_BELOW_MIN: 'Ask is below the entry minimum',
  ASK_ABOVE_MAX: 'Ask is above the maximum price',
  CRASH_GUARD: 'Price fell suddenly, waiting',
  FLIP_GUARD: 'Market just flipped, waiting',
  CHOP_GUARD: 'Price is jumping up and down',
  JUMP_GUARD: 'A sudden price jump was detected',
  SPREAD_TOO_WIDE: 'Bid/ask spread is too wide',
  Z_TOO_LOW: 'BTC is too close to the price to beat',
  VOL_SPIKE: 'BTC volatility just spiked',
  NO_BTC_DATA: 'No BTC data yet',
  WAITING_CALM: 'Waiting for the price to calm down',
  NO_HISTORY: 'Collecting price history',
  BOTH_SIDES_QUALIFY: 'Both sides qualify, book looks unstable',
  GAP_TOO_SMALL: 'BTC gap is below the minimum',
  MAX_ENTRIES: 'Max entries for this market reached',
  OK_BUY: 'All rules match, buying',
  TAKE_PROFIT: 'Sell price reached',
  STOP_LOSS: 'Stop loss',
};
const reasonText = (r) => (r ? REASON_TEXT[r] || String(r).replace(/_/g, ' ').toLowerCase() : '');

const remainingNow = () => (snap && snap.market && endLocalMs != null ? (endLocalMs - Date.now()) / 1000 : null);

function applyState(s) {
  if (!s) return;
  const m = s.market;
  const marketChanged = (m ? m.market_id : null) !== histMarket;
  if (m && typeof m.remaining_seconds === 'number') {
    const fresh = Date.now() + m.remaining_seconds * 1000;
    // follow the server clock, but smoothly: a late frame must not make the countdown jump back
    endLocalMs = endLocalMs == null || marketChanged || Math.abs(fresh - endLocalMs) > 600 ? fresh : endLocalMs * 0.9 + fresh * 0.1;
  } else if (!m) {
    endLocalMs = null;
  }
  snap = s;
  if (feed.state !== 'live') {
    // a frame arrived, so the feed is live (the "live" event can come before this window is listening)
    feed = { state: 'live', detail: '' };
    renderConn();
  }
  if (marketChanged) {
    histMarket = m ? m.market_id : null;
    history = [];
    reseed();
  }
  const price = s.btc && s.btc.price;
  const now = Date.now();
  if (ok(price) && now - lastPush >= 250) {
    lastPush = now;
    history.push([now, price]);
    if (history.length > 900) history.shift();
  }
  renderHero();
  renderTap();
  renderAuto();
  renderSpark();
}

function reseed() {
  if (!snap || !snap.market || !seed.length) return;
  const start = Date.parse(snap.market.window_start);
  if (!Number.isFinite(start)) return;
  const old = seed.filter((t) => t[0] >= start).map((t) => [t[0], t[1]]);
  const lastSeed = old.length ? old[old.length - 1][0] : 0;
  history = old.concat(history.filter((h) => h[0] > lastSeed));
}

// ---- hero card -----------------------------------------------------------------------------------------

function setPill(el, text, color, bg) {
  if (!text) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  el.textContent = text;
  el.style.color = color;
  el.style.background = bg;
}

function renderHero() {
  const m = snap && snap.market;
  const rem = remainingNow();
  const st = (snap && snap.strategy) || {};
  const acct = (snap && snap.account) || null;
  const btc = (snap && snap.btc) || null;
  const stage = m && rem != null ? ringStage(!!st.in_window, rem, st) : null;
  const accent = stage != null ? COLORS.warn : COLORS.primary;
  $('hero').style.setProperty('--accent', accent);

  const fraction = m && rem != null && m.duration_seconds > 0 ? Math.min(1, Math.max(0, rem / m.duration_seconds)) : 0;
  $('ring').hidden = !(m && rem != null);
  if (m && rem != null) {
    const ringColor = stage != null ? RING[stage] : RING.wait;
    $('ring').style.setProperty('--ring', ringColor);
    $('ringLabel').textContent = stage != null ? 'STAGE ' + stage : 'WAITING';
    $('ringNum').textContent = String(Math.ceil(Math.max(0, rem)));
    const arc = $('ringArc');
    arc.style.display = fraction > 0 ? '' : 'none';
    arc.setAttribute('stroke-dasharray', (RING_LEN * fraction).toFixed(2) + ' ' + RING_LEN.toFixed(2));
  }
  $('barFill').style.width = fraction * 100 + '%';
  $('closesLabel').textContent = m ? 'Closes in' : 'Waiting for the next window';
  const clock = $('clock');
  clock.textContent = rem == null ? '--:--' : clockText(rem);
  clock.style.color = m ? accent : COLORS.muted;

  const settling = acct && acct.positions_awaiting_settlement > 0 ? acct.positions_awaiting_settlement : 0;
  setPill(
    $('settlePill'),
    settling ? settling + ' settling' + (acct.pending_redeems > 0 ? ' · ' + acct.pending_redeems + ' redeem' : '') : '',
    COLORS.muted,
    '#1A2438',
  );
  if (m) setPill($('stagePill'), stage != null ? 'STAGE ' + stage : 'OBSERVING', stage != null ? COLORS.warn : '#D6E3F7', stage != null ? '#33260D' : '#1C2D47');
  else setPill($('stagePill'), '', '', '');

  $('btcPrice').textContent = usdGrouped(btc && btc.price);
  let feedText = 'off';
  let feedColor = COLORS.muted;
  if (btc && btc.enabled) {
    if (!btc.connected) [feedText, feedColor] = ['disconnected', COLORS.down];
    else if (btc.stale) [feedText, feedColor] = ['stale', COLORS.warn];
    else [feedText, feedColor] = ['live', COLORS.up];
  }
  $('feedDot').style.background = feedColor;
  $('feedText').textContent = btc && ok(btc.age_ms) ? feedText + ' ' + num(btc.age_ms / 1000, 1) + ' s' : feedText;

  $('gaprow').hidden = !btc;
  if (btc) {
    const diff = btc.diff;
    if (ok(diff) && diff > 0) setPill($('gapPill'), 'Gap ' + signedUsd(diff), COLORS.up, '#0F2A1E');
    else if (ok(diff) && diff < 0) setPill($('gapPill'), 'Gap ' + signedUsd(diff), COLORS.down, '#331519');
    else if (ok(diff)) setPill($('gapPill'), 'Gap ' + signedUsd(diff), COLORS.muted, '#1A2438');
    else setPill($('gapPill'), '', '', '');
    $('beat').textContent = 'To beat ' + usdGrouped(btc.price_to_beat);
  }
  const err = btc && btc.last_error;
  $('btcErr').hidden = !err;
  if (err) $('btcErr').textContent = err;

  const set = (id, text, color) => {
    const el = $(id);
    el.textContent = text;
    el.style.color = color || '';
  };
  set('sBal', usdGrouped(acct && acct.balance));
  set('sDay', signedUsd(acct && acct.daily_pnl), pnlColor(acct && acct.daily_pnl));
  set('sReal', signedUsd(acct && acct.realized_pnl), pnlColor(acct && acct.realized_pnl));
  set('sUnreal', signedUsd(acct && acct.unrealized_pnl), pnlColor(acct && acct.unrealized_pnl));
  set('sTrades', acct ? String(acct.trades_today) : '—');

  const ended = !m || rem == null || rem <= 0;
  if (ended !== lastEnded) {
    lastEnded = ended;
    renderTap();
  }
}

function renderSpark() {
  const cv = $('spark');
  const w = cv.clientWidth;
  const h = 18;
  if (!w) return;
  const dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(w * dpr)) {
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
  }
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  let pts = history.map((p) => p[1]);
  const maxPts = 240;
  if (pts.length > maxPts) {
    const step = pts.length / maxPts;
    pts = Array.from({ length: maxPts }, (_, i) => pts[Math.min(pts.length - 1, Math.floor(i * step))]).concat(pts[pts.length - 1]);
  }
  const ref = snap && snap.btc && ok(snap.btc.price_to_beat) ? snap.btc.price_to_beat : null;
  if (!pts.length && ref == null) return;
  let lo = Math.min(...pts, ...(ref != null ? [ref] : []));
  let hi = Math.max(...pts, ...(ref != null ? [ref] : []));
  if (hi - lo < 1e-9) {
    lo -= 1;
    hi += 1;
  }
  const pad = 4;
  const y = (v) => pad + (1 - (v - lo) / (hi - lo)) * (h - pad * 2);
  if (ref != null) {
    ctx.save();
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = 'rgba(154,168,192,.55)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, y(ref));
    ctx.lineTo(w, y(ref));
    ctx.stroke();
    ctx.restore();
  }
  if (pts.length < 2) return;
  const x = (i) => 3 + (i / (pts.length - 1)) * (w - 6);
  ctx.strokeStyle = COLORS.primary;
  ctx.lineWidth = 2;
  ctx.lineJoin = 'round';
  ctx.beginPath();
  pts.forEach((v, i) => (i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v))));
  ctx.stroke();
  ctx.fillStyle = COLORS.primary;
  ctx.beginPath();
  ctx.arc(x(pts.length - 1), y(pts[pts.length - 1]), 3.5, 0, Math.PI * 2);
  ctx.fill();
}

// ---- one-tap card --------------------------------------------------------------------------------------

const minAskNow = () => (cfg.tapMinAsk != null ? cfg.tapMinAsk : snap && snap.tap && ok(snap.tap.min_ask) ? snap.tap.min_ask : TAP_MIN_ASK_DEFAULT);
const tooLow = (ask) => ok(ask) && ask < minAskNow() - 1e-9;

function blockedReason() {
  if (!snap || feed.state !== 'live') {
    return feed.state === 'auth' ? 'Wrong or missing API token: open settings' : feed.state === 'idle' ? 'Set the bot address in settings' : 'Not connected to the bot';
  }
  const rem = remainingNow();
  if (!cfg.tapEnabled) return 'One-tap is OFF: tap the OFF button to turn it on';
  if (snap.bot && snap.bot.kill_switch) return 'Kill switch is on';
  if (snap.bot && snap.bot.manual_ready === false) return 'Live trading is off in .env';
  if (!snap.market || rem == null || rem <= 0) return 'Waiting for the next market';
  return null;
}

function bookOf(side) {
  return snap && snap.books ? snap.books[side === 'UP' ? 'up' : 'down'] : null;
}

function canBuy(side) {
  const ask = bookOf(side) && bookOf(side).best_ask;
  return cfg.tapEnabled && blockedReason() == null && selectedSide === side && ok(ask) && !tooLow(ask) && !tapLocked && busyKey == null;
}

// The direction hint (backend app/strategy/hint.py): which way the round leans. A hint only, it never blocks or triggers a buy.
function renderHint() {
  const el = $('hint');
  const h = snap && snap.hint;
  if (!h) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  el.className = 'hint';
  if (!h.available || !h.lean) {
    el.textContent = 'Hint: ' + (h.reason || 'waiting for data');
    return;
  }
  const flat = h.strength === 'toss-up';
  if (!flat) el.classList.add(h.lean === 'UP' ? 'up' : 'down');
  // the edge of the side the headline names, so the line never says one side and prices the other
  const edge = h.lean === 'UP' ? h.edge_up : h.edge_down;
  const valueSide = h.best_side && h.best_side !== h.lean && ok(h.best_edge) && h.best_edge > 0 ? h.best_side : null;
  const c = ok(edge) ? Math.round(edge * 100) : null;
  const gap = ok(h.gap) ? (h.gap >= 0 ? '+' : '-') + '$' + Math.abs(h.gap).toFixed(0) : '—';
  el.title = 'Hint only, not a prediction. Up ' + Math.round((h.p_up || 0) * 100) + '% / Down ' + Math.round((h.p_down || 0) * 100) + '%. Edge = win chance minus the ask minus the taker fee, before slippage.' +
    (valueSide ? ' The market prices ' + (valueSide === 'UP' ? 'Up' : 'Down') + ' lower than this hint does (' + Math.round(h.best_edge * 100) + '¢): a price difference, not a call that it wins.' : '');
  el.innerHTML = '';
  const add = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    n.textContent = text;
    el.appendChild(n);
    return n;
  };
  add('span', 'hl', (h.strength === 'strong' ? 'Strong ' : flat ? 'Slight ' : 'Lean ') + (h.lean === 'UP' ? 'Up' : 'Down'));
  add('b', '', Math.round((h.p_lean || 0) * 100) + '%');
  add('span', 'hg', 'gap ' + gap);
  add('span', 'he' + (c !== null && c > 2 ? ' pos' : c !== null && c < 0 ? ' neg' : ''), 'edge ' + (c === null ? '—' : (c > 0 ? '+' : '') + c + '¢'));
}

function renderTap() {
  if (!cfg) return;
  const live = !!(snap && snap.bot && snap.bot.mode === 'live');
  $('tap').classList.toggle('live', live);
  const onoff = $('onoff');
  onoff.textContent = cfg.tapEnabled ? 'ON' : 'OFF';
  onoff.classList.toggle('on', !!cfg.tapEnabled);
  $('bal').textContent = usdGrouped(snap && snap.account && snap.account.balance);
  $('tapBody').hidden = !cfg.tapExpanded;
  $('chev').classList.toggle('open', !!cfg.tapExpanded);
  const blocked = blockedReason();
  renderHint();
  const note = $('blocked');
  note.hidden = !blocked;
  if (blocked) note.textContent = blocked;

  for (const side of ['UP', 'DOWN']) {
    const row = document.querySelector('.side[data-side="' + side + '"]');
    const book = bookOf(side);
    const ask = book ? book.best_ask : null;
    const bid = book ? book.best_bid : null;
    const tile = row.querySelector('.tile');
    tile.classList.toggle('sel', selectedSide === side);
    row.querySelector('.bid').textContent = 'bid ' + num(ok(bid) ? bid * 100 : null, 0);
    const askEl = row.querySelector('.ask');
    askEl.textContent = cents(ask);
    askEl.classList.toggle('low', tooLow(ask));
    const strat = (snap && snap.strategy) || {};
    row.querySelector('.armed').hidden = !(side === 'UP' ? strat.up_armed : strat.down_armed);
    // the price flashes green / red for a moment when it goes up / down
    const prev = lastAsk[side];
    if (ok(ask) && ok(prev) && ask !== prev) {
      const f = row.querySelector('.flash');
      f.classList.remove('fu', 'fd');
      f.classList.add(ask > prev ? 'fu' : 'fd');
      clearTimeout(flashTimer[side]);
      flashTimer[side] = setTimeout(() => f.classList.remove('fu', 'fd'), 450);
    }
    lastAsk[side] = ok(ask) ? ask : null;
    const allowed = canBuy(side);
    row.querySelectorAll('.buy').forEach((btn) => {
      const i = Number(btn.dataset.i);
      const amount = cfg.amounts[i];
      btn.querySelector('.amt').textContent = busyKey === side + ':' + amount ? '…' : tapMoney(amount);
      btn.querySelector('.win').textContent = tapWin(amount, ask);
      btn.disabled = !allowed;
    });
  }
}

let toastTimer = null;
function toast(text, kind) {
  const el = $('toast');
  el.textContent = text;
  el.className = kind;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 4500);
}

async function onBuy(side, index) {
  if (!canBuy(side)) return;
  const amount = cfg.amounts[index];
  busyKey = side + ':' + amount;
  tapLocked = true;
  renderTap();
  const unlock = setTimeout(() => {
    tapLocked = false;
    renderTap();
  }, TAP_LOCK_MS);
  let res;
  try {
    res = await bridge.tapBuy(side, amount, minAskNow());
  } catch (e) {
    res = { ok: false, error: String((e && e.message) || e) };
  }
  busyKey = null;
  if (res && res.ok) {
    const fill = res.fill;
    toast(
      side + ' bought: ' +
        (fill && fill.filled_size > 0
          ? fill.filled_size.toFixed(1) + ' shares' + (fill.avg_price ? ' at ' + (fill.avg_price * 100).toFixed(1) + '¢' : '') + ' for $' + amount.toFixed(2)
          : '$' + amount.toFixed(2) + ' order sent'),
      'ok',
    );
  } else if (!res || res.error !== 'ignored') {
    clearTimeout(unlock);
    setTimeout(() => {
      tapLocked = false;
      renderTap();
    }, TAP_LOCK_MS);
    toast('One-tap buy failed: ' + ((res && res.error) || 'unknown error'), 'bad');
  }
  renderTap();
}

// ---- Auto Trade view (own Start / Stop, separate from the main bot) -------------------------------------

function autoState() {
  return (snap && snap.autotrade) || null;
}

function setView(next) {
  view = next === 'auto' ? 'auto' : 'tap';
  $('tap').hidden = view !== 'tap';
  $('auto').hidden = view !== 'auto';
  for (const id of ['tabTap', 'tabAuto']) {
    const on = (id === 'tabAuto') === (view === 'auto');
    $(id).classList.toggle('on', on);
    $(id).setAttribute('aria-selected', String(on));
  }
  renderAuto();
  if (view === 'auto') pollAutoFeed();
  report();
}

const CHIP = {
  STOPPED: ['STOPPED', ''],
  STOPPED_POSITION_OPEN: ['STOPPED · 1 POSITION OPEN', 'stoppos'],
  WAITING_FOR_WINDOW: ['WAITING FOR WINDOW', 'wait'],
  ARMED: ['ARMED', 'armed'],
  IN_POSITION: ['IN POSITION', 'inpos'],
  BLOCKED: ['BLOCKED', 'blocked'],
};

function renderAuto() {
  const a = autoState();
  // the tab dot: green while Auto Trade runs, amber while stopped with a position left to manage
  const dot = $('tabAutoDot');
  dot.hidden = !(a && (a.running || a.status === 'STOPPED_POSITION_OPEN'));
  dot.classList.toggle('pos', !!a && !a.running);
  if (view !== 'auto') return;

  const live = !!(a && a.mode === 'live');
  $('auto').classList.toggle('live', live);
  setPill($('aMode'), a ? (live ? 'LIVE' : 'PAPER') : '', live ? COLORS.down : COLORS.up, live ? '#331519' : '#0F2A1E');

  const [chipText, chipCls] = a ? CHIP[a.status] || [a.status, ''] : ['NO DATA', ''];
  $('aChip').textContent = a && a.status === 'BLOCKED' && a.reason ? 'BLOCKED: ' + reasonText(a.reason) : chipText;
  $('aChip').className = 'chip ' + chipCls;
  $('aCycle').textContent = a && a.cycle > 0 ? 'cycle ' + a.cycle : '';
  $('aReason').textContent = !a ? 'Waiting for the bot' : a.last_error ? a.last_error : a.reason && a.status !== 'BLOCKED' ? reasonText(a.reason) : '';

  // Start / Stop: Stop never asks, Start arms for 4 s and the second click starts
  const toggle = $('aToggle');
  const armed = Date.now() < autoStartArmedUntil;
  toggle.disabled = !a || autoBusyNow || feed.state !== 'live';
  toggle.textContent = autoBusyNow ? '…' : a && a.running ? 'STOP' : armed ? 'CONFIRM START' : 'START';
  toggle.className = 'abtn ' + (a && a.running ? 'stop' : 'start');
  $('aPhraseRow').hidden = !(autoPhraseNeeded && a && !a.running && live);

  const pos = a && a.position;
  $('aSell').hidden = !pos;
  $('aSell').disabled = autoBusyNow || !pos;
  $('aSell').textContent = pos ? 'SELL ' + pos.side : 'SELL';

  // window progress and the buy band
  const wl = a && ok(a.window_seconds) ? a.window_seconds : 0;
  const sl = a && ok(a.seconds_left) ? a.seconds_left : null;
  const inWin = !!(a && a.in_window && sl != null && wl > 0);
  $('aWinFill').style.width = (inWin ? Math.min(1, Math.max(0, 1 - sl / wl)) * 100 : 0) + '%';
  $('aWinText').textContent = sl == null ? 'no market' : inWin ? Math.ceil(sl) + ' s left in window' : sl > wl ? 'window opens in ' + Math.ceil(sl - wl) + ' s' : 'window closed';
  $('aBand').textContent = a ? 'buy ' + cents(a.next_min_ask, 0) + ' – ' + cents(a.max_ask, 0) : '';

  // both sides: ask / bid, a frame around a side whose ask is inside the band
  for (const side of ['UP', 'DOWN']) {
    const row = document.querySelector('.aq[data-aside="' + side + '"]');
    const book = bookOf(side);
    const ask = book ? book.best_ask : null;
    const bid = book ? book.best_bid : null;
    row.querySelector('.aask').textContent = cents(ask);
    row.querySelector('.abid').textContent = 'bid ' + num(ok(bid) ? bid * 100 : null, 0);
    const inBand = !!a && ok(ask) && ask >= a.next_min_ask - 1e-9 && ask <= a.max_ask + 1e-9;
    row.classList.toggle('inband', inBand);
    const flag = row.querySelector('.aflag');
    flag.textContent = pos && pos.side === side ? 'HELD' : inBand ? 'IN BAND' : '';
  }

  // current position
  $('aPos').hidden = !pos;
  if (pos) {
    $('aPosSide').textContent = pos.side;
    $('aPosSide').style.color = pos.side === 'UP' ? COLORS.up : COLORS.down;
    $('aPosShares').textContent = num(pos.shares, 2) + ' sh';
    $('aPosEntry').textContent = '@ ' + cents(pos.entry_price);
    $('aPosPnl').textContent = pos.pending ? 'pending' : signedUsd(pos.pnl);
    $('aPosPnl').style.color = pos.pending ? COLORS.muted : pnlColor(pos.pnl);
    $('aPosTarget').textContent = 'sells at ' + cents(pos.target) + (ok(pos.bid) ? ' · bid now ' + cents(pos.bid) : '');
  }

  const err = !a ? null : a.last_error;
  $('aErr').hidden = !err;
  if (err) $('aErr').textContent = err;
}

function renderAutoFeed() {
  const ul = $('aFeed');
  ul.textContent = '';
  const rows = autoFeed.slice(0, 8);
  if (!rows.length) {
    const li = document.createElement('li');
    li.innerHTML = '<span class="r muted">No decisions yet</span>';
    ul.appendChild(li);
    return;
  }
  for (const d of rows) {
    const li = document.createElement('li');
    if (d.reason === 'OK_BUY') li.className = 'buy';
    const t = document.createElement('span');
    t.className = 't mono';
    const when = new Date(d.time);
    t.textContent = Number.isNaN(when.getTime()) ? '--:--:--' : when.toLocaleTimeString('en-GB');
    const r = document.createElement('span');
    r.className = 'r';
    r.textContent = (d.side ? d.side + ' · ' : '') + reasonText(d.reason) + (ok(d.ask) ? ' · ask ' + cents(d.ask, 0) : '');
    li.append(t, r);
    ul.appendChild(li);
  }
}

let autoPolling = false;
async function pollAutoFeed() {
  if (autoPolling || view !== 'auto' || feed.state !== 'live') return;
  autoPolling = true;
  try {
    const res = await bridge.autoDecisions();
    if (res && res.ok) {
      autoFeed = res.decisions;
      renderAutoFeed();
      report();
    }
  } finally {
    autoPolling = false;
  }
}

async function runAuto(action, okText) {
  autoBusyNow = true;
  renderAuto();
  let res;
  try {
    res = await action();
  } catch (e) {
    res = { ok: false, error: String((e && e.message) || e) };
  }
  autoBusyNow = false;
  if (res && res.ok) {
    if (okText) toast(okText, 'ok');
  } else if (!res || res.error !== 'ignored') {
    toast('Auto Trade: ' + ((res && res.error) || 'unknown error'), 'bad');
  }
  renderAuto();
  pollAutoFeed();
}

async function onAutoToggle() {
  const a = autoState();
  if (!a || autoBusyNow) return;
  if (a.running) {
    autoStartArmedUntil = 0;
    await runAuto(() => bridge.autoStop(), 'Auto Trade stopped');
    return;
  }
  const live = a.mode === 'live';
  const phrase = $('aPhrase').value.trim();
  if (live && !phrase) {
    autoPhraseNeeded = true; // live needs the confirmation phrase before it can start
    renderAuto();
    $('aPhrase').focus();
    report();
    return;
  }
  if (Date.now() >= autoStartArmedUntil) {
    autoStartArmedUntil = Date.now() + 4000; // first click only arms; Stop never asks
    renderAuto();
    setTimeout(renderAuto, 4100);
    return;
  }
  autoStartArmedUntil = 0;
  await runAuto(() => bridge.autoStart(live ? phrase : ''), 'Auto Trade started');
  $('aPhrase').value = '';
}

async function onAutoSell() {
  const a = autoState();
  if (!a || !a.position || autoBusyNow) return;
  await runAuto(() => bridge.autoSell(), 'Auto Trade position sell sent');
}

// ---- connection badge ----------------------------------------------------------------------------------

function renderConn() {
  const map = {
    live: ['live', 'live'],
    connecting: ['connecting', 'wait'],
    reconnecting: ['reconnecting', 'wait'],
    offline: ['offline', 'bad'],
    auth: ['wrong token', 'bad'],
    idle: ['not set up', 'bad'],
  };
  const [text, cls] = map[feed.state] || ['—', 'wait'];
  $('connText').textContent = text;
  $('conn').className = 'conn ' + cls;
  $('conn').title = feed.detail || 'Connection to the bot';
}

// ---- settings dialog -----------------------------------------------------------------------------------

function openDialog() {
  $('dOn').checked = !!cfg.tapEnabled;
  syncOnText();
  cfg.amounts.forEach((a, i) => ($('dA' + i).value = tapMoney(a).replace('$', '')));
  $('dMin').value = centsText(minAskNow());
  $('dUrl').value = cfg.url || '';
  $('dToken').value = cfg.token || '';
  $('dTokenHint').textContent = cfg.tokenFromEnv
    ? 'The API token is read from the repo .env. Type one here to use another.'
    : 'Same address and token as the phone app. Run on the PC that runs the bot and the .env is found by itself.';
  $('dTop').checked = !!cfg.alwaysOnTop;
  $('dZoom').value = Math.round(cfg.zoom * 100);
  $('dZoomHint').textContent = Math.round(cfg.zoom * 100) + '%';
  const lo = snap && snap.tap && ok(snap.tap.min_usdc) ? snap.tap.min_usdc : 1;
  const hi = snap && snap.tap && ok(snap.tap.max_usdc) ? snap.tap.max_usdc : 100;
  $('dRange').textContent = 'Each from ' + tapMoney(lo) + ' to ' + tapMoney(hi) + '. Saved on this PC.';
  $('dErr').hidden = true;
  $('dlgBack').hidden = false;
  report();
}

function closeDialog() {
  $('dlgBack').hidden = true;
  report();
}

function syncOnText() {
  const on = $('dOn').checked;
  $('dOnTitle').textContent = on ? 'One-tap buy: ON' : 'One-tap buy: OFF';
  $('dOnTitle').classList.toggle('on', on);
  $('dOnHint').textContent = on ? 'A tap on a dollar button buys at once.' : 'Buttons are locked, a stray tap cannot buy.';
}

async function saveDialog() {
  const lo = snap && snap.tap && ok(snap.tap.min_usdc) ? snap.tap.min_usdc : 1;
  const hi = snap && snap.tap && ok(snap.tap.max_usdc) ? snap.tap.max_usdc : 100;
  const parse = (s) => {
    const t = String(s).trim().replace(',', '.');
    return t === '' ? NaN : Number(t);
  };
  const amounts = [0, 1, 2].map((i) => parse($('dA' + i).value));
  amounts.forEach((a, i) => $('dA' + i).parentElement.classList.toggle('bad', !(a >= lo && a <= hi)));
  const minCents = parse($('dMin').value);
  const minBad = !(minCents >= 0 && minCents <= 99);
  $('dMin').parentElement.classList.toggle('bad', minBad);
  const url = $('dUrl').value.trim();
  if (amounts.some((a) => !(a >= lo && a <= hi)) || minBad || !url) {
    $('dErr').textContent = !url ? 'Enter the bot address.' : 'Check the highlighted values.';
    $('dErr').hidden = false;
    report();
    return;
  }
  cfg = await bridge.setConfig({
    url,
    token: $('dToken').value.trim(),
    amounts: amounts.map((a) => Math.round(a * 100) / 100),
    tapEnabled: $('dOn').checked,
    tapMinAsk: minCents / 100,
    alwaysOnTop: $('dTop').checked,
    zoom: Number($('dZoom').value) / 100,
  });
  syncPin();
  closeDialog();
  renderTap();
}

function syncPin() {
  $('btnPin').classList.toggle('on', !!cfg.alwaysOnTop);
  $('btnPin').title = cfg.alwaysOnTop ? 'Always on top: on' : 'Always on top: off';
}

// ---- window size ---------------------------------------------------------------------------------------

let lastReported = 0;
function report() {
  let h = $('shell').offsetHeight;
  if (!$('dlgBack').hidden) h = Math.max(h, $('dlg').offsetHeight + 16);
  if (h && h !== lastReported) {
    lastReported = h;
    bridge.resize(h);
  }
}

// ---- start ---------------------------------------------------------------------------------------------

async function init() {
  cfg = await bridge.getConfig();
  syncPin();
  const first = await bridge.initial();
  if (first.feed) feed = first.feed;
  bridge.onFeed((f) => {
    feed = f;
    renderConn();
    renderTap();
    renderAuto();
  });
  bridge.onTicks((ticks) => {
    seed = Array.isArray(ticks) ? ticks : [];
    reseed();
    renderSpark();
  });
  bridge.onState(applyState);
  if (first.state) applyState(first.state);

  document.querySelectorAll('.tile').forEach((tile) =>
    tile.addEventListener('click', () => {
      selectedSide = selectedSide === tile.dataset.tile ? null : tile.dataset.tile; // tap again to deselect
      renderTap();
    }),
  );
  document.querySelectorAll('.buy').forEach((btn) => btn.addEventListener('click', () => onBuy(btn.dataset.side, Number(btn.dataset.i))));
  $('onoff').addEventListener('click', async (e) => {
    e.stopPropagation();
    cfg = await bridge.setConfig({ tapEnabled: !cfg.tapEnabled });
    renderTap();
  });
  $('gear').addEventListener('click', (e) => {
    e.stopPropagation();
    openDialog();
  });
  $('tapHead').addEventListener('click', async () => {
    cfg = await bridge.setConfig({ tapExpanded: !cfg.tapExpanded });
    renderTap();
    report();
  });
  $('tabTap').addEventListener('click', async () => {
    cfg = await bridge.setConfig({ view: 'tap' });
    setView('tap');
  });
  $('tabAuto').addEventListener('click', async () => {
    cfg = await bridge.setConfig({ view: 'auto' });
    setView('auto');
  });
  $('aToggle').addEventListener('click', onAutoToggle);
  $('aSell').addEventListener('click', onAutoSell);
  $('aPhrase').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.stopPropagation();
      onAutoToggle();
    }
  });
  $('btnPin').addEventListener('click', async () => {
    cfg = await bridge.setConfig({ alwaysOnTop: !cfg.alwaysOnTop });
    syncPin();
  });
  $('btnMin').addEventListener('click', () => bridge.minimize());
  $('btnClose').addEventListener('click', () => bridge.close());
  $('dOn').addEventListener('change', syncOnText);
  $('dZoom').addEventListener('input', () => ($('dZoomHint').textContent = $('dZoom').value + '%'));
  $('dCancel').addEventListener('click', closeDialog);
  $('dSave').addEventListener('click', saveDialog);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !$('dlgBack').hidden) closeDialog();
    if (e.key === 'Enter' && !$('dlgBack').hidden) saveDialog();
  });
  window.addEventListener('resize', renderSpark);
  new ResizeObserver(report).observe($('shell'));
  new ResizeObserver(report).observe($('dlg'));

  renderConn();
  renderHero();
  renderTap();
  setInterval(renderHero, 100); // the countdown ticks smoothly between server frames
  setInterval(pollAutoFeed, 2000); // the Auto Trade decision feed (only while that tab is open)
  setView(cfg.view === 'auto' ? 'auto' : 'tap');
  setTimeout(() => {
    report();
    renderSpark();
  }, 50);
  // no connection yet and nothing set up: open the settings straight away
  if (!first.state && first.feed && first.feed.state === 'idle') openDialog();
}

init();
