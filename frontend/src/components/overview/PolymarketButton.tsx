import { useEffect } from "react";

const ROUND_S = 300;

// Kept outside React, so the window still moves to the next round after a visit to another dashboard page.
let page: Window | null = null;
let shownUrl = "";

/**
 * Opens the round's page on polymarket.com in a small window of this same browser, and moves that window to the
 * next round by itself.
 */
export function PolymarketButton({ roundStartMs }: { roundStartMs: number | null }) {
  const url = (startMs: number | null) => {
    const start = Math.floor((startMs ?? Date.now()) / 1000 / ROUND_S) * ROUND_S;
    return `https://polymarket.com/event/btc-updown-5m-${start}`;
  };

  useEffect(() => {
    if (roundStartMs === null || !page || page.closed || url(roundStartMs) === shownUrl) return;
    shownUrl = url(roundStartMs);
    page.location.replace(shownUrl);
  }, [roundStartMs]);

  const open = () => {
    const target = window.open("", "polybot-polymarket", "popup,width=430,height=720");
    if (!target) return; // the browser blocked the window
    try {
      target.opener = null; // the site gets no handle on the dashboard
    } catch {
      /* already on polymarket.com */
    }
    shownUrl = url(roundStartMs);
    target.location.replace(shownUrl);
    target.focus();
    page = target;
  };

  return (
    <button
      type="button"
      onClick={open}
      title="Open this round on polymarket.com (price to beat and gap)"
      className="rounded-lg border hairline bg-black/15 px-2 py-1 text-[12px] font-semibold text-slate-300 hover:text-slate-100"
    >
      Polymarket ↗
    </button>
  );
}
