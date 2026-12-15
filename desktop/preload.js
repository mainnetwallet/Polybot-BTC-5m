'use strict';
const { contextBridge, ipcRenderer } = require('electron');

const on = (channel, cb) => {
  const handler = (_event, ...args) => cb(...args);
  ipcRenderer.on(channel, handler);
  return () => ipcRenderer.removeListener(channel, handler);
};

contextBridge.exposeInMainWorld('polybot', {
  getConfig: () => ipcRenderer.invoke('cfg:get'),
  setConfig: (partial) => ipcRenderer.invoke('cfg:set', partial),
  initial: () => ipcRenderer.invoke('feed:get'),
  tapBuy: (side, amount, minAsk) => ipcRenderer.invoke('tap:buy', { side, amount, minAsk }),
  autoStart: (phrase) => ipcRenderer.invoke('auto:start', phrase),
  autoStop: () => ipcRenderer.invoke('auto:stop'),
  autoSell: () => ipcRenderer.invoke('auto:sell'),
  autoDecisions: () => ipcRenderer.invoke('auto:decisions'),
  resize: (height) => ipcRenderer.send('win:resize', height),
  minimize: () => ipcRenderer.send('win:minimize'),
  close: () => ipcRenderer.send('win:close'),
  onState: (cb) => on('state', cb),
  onFeed: (cb) => on('feed', cb),
  onTicks: (cb) => on('ticks', cb),
});
