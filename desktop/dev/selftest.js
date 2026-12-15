'use strict';
// node dev/selftest.js : starts the mock bot and checks the client (feed, tap-buy, auth failure, retry on a stale socket)
const { spawn } = require('child_process');
const assert = require('assert');
const { BotClient, normalizeBase, mergeTick, slim } = require('../bot-client');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms = 5000) => {
  const t = Date.now();
  while (Date.now() - t < ms) {
    if (fn()) return;
    await sleep(25);
  }
  throw new Error('timeout waiting for condition: ' + fn);
};

(async () => {
  assert.strictEqual(normalizeBase('8000'), 'http://127.0.0.1:8000');
  assert.strictEqual(normalizeBase('192.168.1.20:8000/'), 'http://192.168.1.20:8000');
  assert.strictEqual(normalizeBase('abc.trycloudflare.com'), 'https://abc.trycloudflare.com');
  const merged = mergeTick(
    { books: { up: 1 }, strategy: { a: 1, up_ask: 0.5 }, market: { remaining_seconds: 100 } },
    { books: { up: 2 }, remaining_seconds: 99, strategy: { up_ask: 0.6 } },
  );
  assert.deepStrictEqual([merged.books.up, merged.strategy.up_ask, merged.strategy.a, merged.market.remaining_seconds], [2, 0.6, 1, 99]);
  assert.strictEqual(slim(null), null);
  // the direction hint survives the slim snapshot and a tick replaces it
  const hint = { available: true, lean: 'UP', p_lean: 0.7 };
  assert.deepStrictEqual(slim({ hint }).hint, hint);
  assert.strictEqual(slim({}).hint, null);
  assert.strictEqual(mergeTick({ hint: null, books: {} }, { books: {}, hint }).hint, hint);
  assert.strictEqual(mergeTick({ hint, books: {} }, { books: {} }).hint, hint); // a tick without a hint keeps the last one
  // the Auto Trade object survives the slim snapshot
  const autotrade = { running: true, status: 'ARMED' };
  assert.deepStrictEqual(slim({ autotrade }).autotrade, autotrade);
  assert.strictEqual(slim({}).autotrade, null);

  const mock = spawn('node', ['dev/mock-server.js'], { env: Object.assign({}, process.env, { PORT: '18765', MOCK_TOKEN: 'secret' }), stdio: ['ignore', 'pipe', 'inherit'] });
  let mockOut = '';
  mock.stdout.on('data', (d) => (mockOut += d));
  try {
    await until(() => mockOut.includes('mock bot on'));

    // wrong token -> auth state, no endless retry
    const bad = new BotClient(() => ({ url: 'http://127.0.0.1:18765', token: 'nope' }));
    bad.start();
    await until(() => bad.feed === 'auth');
    bad.stop();
    console.log('ok  wrong token -> auth');

    // right token -> live feed + slim state + ticks
    const c = new BotClient(() => ({ url: 'http://127.0.0.1:18765', token: 'secret' }));
    let states = 0;
    let lastState = null;
    let ticks = 0;
    c.on('state', (s) => ((states += 1), (lastState = s)));
    c.on('ticks', (t) => (ticks = t.length));
    c.start();
    await until(() => c.feed === 'live' && states >= 3 && ticks > 0);
    assert.ok(lastState.market.market_id.startsWith('mock-'));
    assert.ok(lastState.books.up.best_ask > 0 && lastState.btc.price > 0);
    assert.ok(!('positions' in lastState), 'state is slimmed');
    console.log(`ok  live feed: ${states} frames, ${ticks} history ticks`);

    // tap buy: one request, second tap inside a second ignored
    const [r1, r2] = await Promise.all([c.tapBuy({ side: 'UP', amount: 1, minAsk: 0.4 }), c.tapBuy({ side: 'UP', amount: 1, minAsk: 0.4 })]);
    assert.ok(r1.ok && r1.fill && r1.fill.filled_size > 0, JSON.stringify(r1));
    assert.strictEqual(r2.error, 'ignored');
    console.log('ok  tap-buy filled', r1.fill.filled_size.toFixed(2), 'shares; double tap ignored');
    assert.ok((mockOut.match(/tap-buy/g) || []).length === 1, 'exactly one buy reached the bot');
    await sleep(1100);
    const r3 = await c.tapBuy({ side: 'UP', amount: 1, minAsk: 0.99 });
    assert.ok(!r3.ok && /lowest share price/.test(r3.error), JSON.stringify(r3));
    console.log('ok  server refusal is passed on:', r3.error);

    // Auto Trade: own Start / Stop, independent of everything else; the object rides on the state frames
    assert.ok(lastState.autotrade && lastState.autotrade.running === false, 'Auto Trade starts STOPPED');
    const a1 = await c.autoStart('');
    assert.ok(a1.ok, JSON.stringify(a1));
    await until(() => lastState.autotrade && lastState.autotrade.running === true);
    const dup = await c.autoStop(); // inside the 1 s lock: a second click is ignored
    assert.strictEqual(dup.error, 'ignored');
    await sleep(1100);
    // 60 s before the end = inside the 100 s window: the mock buys one position, one at a time
    await c.request('POST', '/mock/seek?s=60');
    await until(() => lastState.autotrade && lastState.autotrade.position && lastState.autotrade.status === 'IN_POSITION');
    assert.strictEqual(lastState.autotrade.entries, 1);
    const dec = await c.autoDecisions();
    assert.ok(dec.ok && dec.decisions.some((d) => d.reason === 'OK_BUY'), JSON.stringify(dec));
    const a2 = await c.autoStop();
    assert.ok(a2.ok, JSON.stringify(a2));
    await until(() => lastState.autotrade.running === false && lastState.autotrade.status === 'STOPPED_POSITION_OPEN');
    await sleep(1100);
    const a3 = await c.autoSell();
    assert.ok(a3.ok, JSON.stringify(a3));
    await until(() => lastState.autotrade.position === null && lastState.autotrade.status === 'STOPPED');
    console.log('ok  auto trade: start, one position, stop keeps it, sell frees it; double click ignored');

    // keep-alive survives idle > uvicorn timeout? (mock has no timeout; just check warm requests work)
    await sleep(3500);
    const r4 = await c.request('GET', '/api/state');
    assert.ok(r4.market);
    console.log('ok  warm request after idle');

    // bot goes away -> reconnecting/offline, comes back is covered by backoff; just check state flips
    mock.kill();
    await until(() => c.feed === 'reconnecting' || c.feed === 'offline', 8000);
    console.log('ok  bot gone ->', c.feed);
    c.stop();
    console.log('ALL OK');
    process.exit(0);
  } catch (e) {
    console.error('FAILED', e);
    mock.kill();
    process.exit(1);
  }
})();
