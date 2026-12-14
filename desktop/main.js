'use strict';
const { app, BrowserWindow, ipcMain, screen } = require('electron');
const fs = require('fs');
const path = require('path');
const { BotClient } = require('./bot-client');

if (process.env.POLYBOT_USER_DATA) app.setPath('userData', process.env.POLYBOT_USER_DATA);

const BASE_WIDTH = 400; // the phone layout is about 400 dp wide
const DEFAULTS = {
  url: 'http://127.0.0.1:8000',
  token: '',
  amounts: [1, 2, 5],
  tapEnabled: false, // OFF by default: a stray click can never buy
  tapExpanded: true,
  tapMinAsk: null, // null = the server's minimum (40 cents)
  view: 'tap', // which tab the window shows: 'tap' (one-tap buy) or 'auto' (Auto Trade)
  zoom: 1,
  alwaysOnTop: true,
  x: null,
  y: null,
};

let cfg = Object.assign({}, DEFAULTS);
let win = null;
let client = null;
let lastHeight = 360;

// ---- config ---------------------------------------------------------------------------------------------

const cfgFile = () => path.join(app.getPath('userData'), 'config.json');

function loadConfig() {
  try {
    cfg = Object.assign({}, DEFAULTS, JSON.parse(fs.readFileSync(cfgFile(), 'utf8')));
  } catch (_) {
    cfg = Object.assign({}, DEFAULTS);
  }
}

function saveConfig() {
  try {
    fs.mkdirSync(path.dirname(cfgFile()), { recursive: true });
    fs.writeFileSync(cfgFile(), JSON.stringify(cfg, null, 2));
  } catch (_) {
    /* the choice then only lasts until the app closes */
  }
}

/** The repo's own .env (this app lives in <repo>/desktop): used only when nothing was typed in settings. */
function repoEnv() {
  try {
    const text = fs.readFileSync(path.join(__dirname, '..', '.env'), 'utf8');
    const get = (key) => {
      const m = text.match(new RegExp('^\\s*' + key + '\\s*=\\s*(.*)$', 'm'));
      return m ? m[1].trim().replace(/^["']|["']$/g, '') : '';
    };
    return { token: get('API_TOKEN'), port: get('PORT') };
  } catch (_) {
    return { token: '', port: '' };
  }
}

function connection() {
  const env = repoEnv();
  const url = cfg.url === DEFAULTS.url && env.port ? `http://127.0.0.1:${env.port}` : cfg.url;
  return { url, token: cfg.token || env.token };
}

function publicConfig() {
  const env = repoEnv();
  return Object.assign({}, cfg, { tokenFromEnv: !cfg.token && !!env.token });
}

// ---- window ---------------------------------------------------------------------------------------------

function startPosition(width, height) {
  if (Number.isFinite(cfg.x) && Number.isFinite(cfg.y)) {
    const visible = screen.getAllDisplays().some((d) => {
      const b = d.workArea;
      return cfg.x + 60 > b.x && cfg.x < b.x + b.width - 60 && cfg.y + 30 > b.y && cfg.y < b.y + b.height - 30;
    });
    if (visible) return { x: cfg.x, y: cfg.y };
  }
  const wa = screen.getPrimaryDisplay().workArea;
  return { x: wa.x + wa.width - width - 16, y: wa.y + 16 };
}

/** Keeps the window above everything, fullscreen apps and the taskbar included. */
function pin() {
  if (!win || win.isDestroyed()) return;
  if (cfg.alwaysOnTop) {
    win.setAlwaysOnTop(true, 'screen-saver');
    win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true, skipTransformProcessType: true });
  } else {
    win.setAlwaysOnTop(false);
    win.setVisibleOnAllWorkspaces(false);
  }
}

function applySize(height) {
  if (!win || win.isDestroyed()) return;
  lastHeight = Math.max(120, Math.ceil(height));
  const w = Math.round(BASE_WIDTH * cfg.zoom);
  const h = Math.ceil(lastHeight * cfg.zoom);
  // min = max pins the size without turning "resizable" off (some platforms ignore size changes then)
  win.setMinimumSize(w, h);
  win.setMaximumSize(w, h);
  win.setContentSize(w, h);
}

function createWindow() {
  const width = Math.round(BASE_WIDTH * cfg.zoom);
  const pos = startPosition(width, lastHeight);
  win = new BrowserWindow({
    width,
    height: Math.ceil(lastHeight * cfg.zoom),
    x: pos.x,
    y: pos.y,
    useContentSize: true,
    frame: false,
    resizable: true,
    maximizable: false,
    fullscreenable: false,
    show: false,
    title: 'Polybot One-tap',
    backgroundColor: '#0B1220',
    alwaysOnTop: cfg.alwaysOnTop,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  });
  win.setMenuBarVisibility(false);
  win.webContents.on('will-navigate', (e) => e.preventDefault());
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'));
  win.webContents.on('did-finish-load', () => win.webContents.setZoomFactor(cfg.zoom));
  if (process.env.POLYBOT_DEBUG) {
    win.webContents.on('console-message', (_e, level, message, line, source) => console.log(`[renderer ${level}] ${message} (${path.basename(source)}:${line})`));
  }
  win.once('ready-to-show', () => {
    applySize(lastHeight);
    win.showInactive();
    pin();
  });

  let moveTimer = null;
  win.on('move', () => {
    clearTimeout(moveTimer);
    moveTimer = setTimeout(() => {
      if (!win || win.isDestroyed() || win.isMinimized()) return;
      const [x, y] = win.getPosition();
      cfg.x = x;
      cfg.y = y;
      saveConfig();
    }, 400);
  });
  // another app can take the top spot (Windows lets the last one that asked win): ask again regularly
  const keepOnTop = setInterval(() => {
    if (win && !win.isDestroyed() && cfg.alwaysOnTop && !win.isMinimized() && win.isVisible()) {
      win.setAlwaysOnTop(true, 'screen-saver');
      win.moveTop();
    }
  }, 1500);
  win.on('blur', pin);
  win.on('restore', pin);
  win.on('closed', () => {
    clearInterval(keepOnTop);
    win = null;
  });
}

// ---- wiring ---------------------------------------------------------------------------------------------

function send(channel, payload) {
  if (win && !win.isDestroyed()) win.webContents.send(channel, payload);
}

function setupClient() {
  client = new BotClient(connection);
  client.on('state', (s) => send('state', s));
  client.on('feed', (f) => send('feed', f));
  client.on('ticks', (t) => send('ticks', t));
  client.start();
}

ipcMain.handle('cfg:get', () => publicConfig());

ipcMain.handle('cfg:set', (_e, partial) => {
  const before = { url: cfg.url, token: cfg.token, zoom: cfg.zoom, alwaysOnTop: cfg.alwaysOnTop };
  const allowed = ['url', 'token', 'amounts', 'tapEnabled', 'tapExpanded', 'tapMinAsk', 'view', 'zoom', 'alwaysOnTop'];
  for (const key of allowed) {
    if (partial && partial[key] !== undefined) cfg[key] = partial[key];
  }
  if (!Array.isArray(cfg.amounts) || cfg.amounts.length !== 3 || cfg.amounts.some((a) => !(a >= 1))) {
    cfg.amounts = DEFAULTS.amounts.slice();
  }
  if (cfg.view !== 'tap' && cfg.view !== 'auto') cfg.view = 'tap';
  cfg.zoom = Math.min(2, Math.max(0.7, Number(cfg.zoom) || 1));
  saveConfig();
  if (cfg.url !== before.url || cfg.token !== before.token) client.restart();
  if (cfg.alwaysOnTop !== before.alwaysOnTop) pin();
  if (cfg.zoom !== before.zoom && win) {
    win.webContents.setZoomFactor(cfg.zoom);
    applySize(lastHeight);
  }
  return publicConfig();
});

ipcMain.handle('feed:get', () => ({ feed: { state: client.feed, detail: '' }, state: require('./bot-client').slim(client.snapshot) }));

// One click = one request: the call goes straight to the bot client.
ipcMain.handle('tap:buy', (_e, args) => client.tapBuy(args || {}));

// Auto Trade: own Start / Stop, Sell and the decision feed (each is one request to /api/autotrade/*)
ipcMain.handle('auto:start', (_e, phrase) => client.autoStart(phrase));
ipcMain.handle('auto:stop', () => client.autoStop());
ipcMain.handle('auto:sell', () => client.autoSell());
ipcMain.handle('auto:decisions', () => client.autoDecisions());

ipcMain.on('win:resize', (_e, h) => {
  if (process.env.POLYBOT_DEBUG) console.log('[main] resize request', h);
  if (Number.isFinite(h)) applySize(h);
});
ipcMain.on('win:minimize', () => win && win.minimize());
ipcMain.on('win:close', () => app.quit());

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      pin();
    }
  });
  app.whenReady().then(() => {
    loadConfig();
    createWindow();
    setupClient();
    // dev helper: POLYBOT_SHOT=/tmp/x.png saves a picture of the window after a moment and quits
    if (process.env.POLYBOT_EVAL) {
      // dev helper: run a snippet in the window (used to click through the UI in tests)
      setTimeout(() => win.webContents.executeJavaScript(process.env.POLYBOT_EVAL).catch((e) => console.log('[eval error]', e && e.message ? e.message : e)), 1800);
    }
    if (process.env.POLYBOT_SHOT) {
      setTimeout(async () => {
        if (process.env.POLYBOT_DEBUG) console.log('[main] content size', win.getContentSize(), 'bounds', win.getBounds());
        const img = await win.webContents.capturePage();
        fs.writeFileSync(process.env.POLYBOT_SHOT, img.toPNG());
        app.quit();
      }, Number(process.env.POLYBOT_SHOT_DELAY || 3000));
    }
  });
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', () => client && client.stop());
}
