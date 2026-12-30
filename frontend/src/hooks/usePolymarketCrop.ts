import { useSyncExternalStore } from "react";

/** A part of the shared picture, as fractions (0 to 1) of its width and height. */
export interface Crop {
  x: number;
  y: number;
  w: number;
  h: number;
}

const CROP_KEY = "polybot.polymarket.crop";

export const canCapture = typeof navigator !== "undefined" && !!navigator.mediaDevices?.getDisplayMedia;

function readCrop(): Crop | null {
  try {
    const saved = JSON.parse(window.localStorage.getItem(CROP_KEY) ?? "null") as Crop | null;
    if (saved && [saved.x, saved.y, saved.w, saved.h].every(Number.isFinite) && saved.w > 0 && saved.h > 0) return saved;
  } catch {
    /* storage blocked or damaged: select the area again */
  }
  return null;
}

// Kept outside React, so the share survives a visit to another dashboard page.
let state: { stream: MediaStream | null; crop: Crop | null; error: string } = {
  stream: null,
  crop: readCrop(),
  error: "",
};
const listeners = new Set<() => void>();

function update(patch: Partial<typeof state>) {
  state = { ...state, ...patch };
  listeners.forEach((listener) => listener());
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

export function stopShare() {
  state.stream?.getTracks().forEach((track) => track.stop());
  update({ stream: null });
}

/** Asks the browser which tab to read. The browser only allows this straight from a click. */
export async function startShare() {
  // Chrome would otherwise jump to the shared tab
  const Controller = (window as unknown as { CaptureController?: new () => { setFocusBehavior(b: string): void } })
    .CaptureController;
  const controller = Controller ? new Controller() : undefined;
  try {
    const stream = await navigator.mediaDevices.getDisplayMedia({
      video: { displaySurface: "browser", frameRate: 15 },
      audio: false,
      selfBrowserSurface: "exclude",
      controller,
    } as DisplayMediaStreamOptions);
    try {
      controller?.setFocusBehavior("no-focus-change");
    } catch {
      /* a whole screen was shared: there is no tab to stay away from */
    }
    stopShare();
    stream.getVideoTracks()[0]?.addEventListener("ended", () => {
      if (state.stream === stream) update({ stream: null });
    });
    update({ stream, error: "" });
  } catch (error) {
    const cancelled = error instanceof DOMException && error.name === "NotAllowedError";
    update({ error: cancelled ? "" : `Could not share: ${error instanceof Error ? error.message : String(error)}` });
  }
}

export function saveCrop(crop: Crop) {
  try {
    window.localStorage.setItem(CROP_KEY, JSON.stringify(crop));
  } catch {
    /* storage blocked: the area just is not remembered */
  }
  update({ crop });
}

export function usePolymarketCrop() {
  return useSyncExternalStore(subscribe, () => state);
}
