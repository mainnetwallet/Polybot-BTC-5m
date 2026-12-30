import { useEffect, useState } from "react";
import { apiToken } from "../../api/client";
import { cx } from "../../lib/format";

/** A connection that says nothing for this long is dead: drop it and connect again. */
const SILENCE_MS = 8000;

/** Polymarket's price row (price to beat and gap), photographed by the server and pushed over a WebSocket. */
export function PriceViewCard() {
  const [picture, setPicture] = useState("");
  const [message, setMessage] = useState("starting on the server…");
  const [info, setInfo] = useState("");

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retry: number | undefined;
    let silence: number | undefined;
    let url = "";

    const show = (next: Blob | null) => {
      if (url) URL.revokeObjectURL(url);
      url = next ? URL.createObjectURL(next) : "";
      setPicture(url);
    };

    const disconnect = () => {
      window.clearTimeout(retry);
      window.clearTimeout(silence);
      if (socket) {
        socket.onmessage = socket.onclose = null;
        socket.close();
        socket = null;
      }
      show(null); // never leave an old price on screen
      setInfo("");
    };

    const reconnect = () => {
      disconnect();
      setMessage("reconnecting…");
      retry = window.setTimeout(connect, 1000);
    };

    const listen = () => {
      window.clearTimeout(silence);
      silence = window.setTimeout(reconnect, SILENCE_MS);
    };

    const connect = () => {
      const protocol = window.location.protocol === "https:" ? "wss" : "ws";
      const token = apiToken();
      const query = token ? `?token=${encodeURIComponent(token)}` : "";
      socket = new WebSocket(`${protocol}://${window.location.host}/api/price-view/ws${query}`);
      socket.onmessage = (event) => {
        listen();
        if (typeof event.data !== "string") {
          show(new Blob([event.data], { type: "image/jpeg" }));
          return;
        }
        try {
          const status = JSON.parse(event.data) as { live?: boolean; error?: string; info?: string };
          setInfo(status.info ?? "");
          if (!status.live) show(null);
          setMessage(status.error || "loading on the server…");
        } catch {
          /* ignore malformed frames */
        }
      };
      socket.onclose = reconnect;
      listen();
    };

    // Connected only while the tab is visible, so the server's browser can close otherwise.
    const onVisibility = () => {
      disconnect();
      if (!document.hidden) connect();
    };

    onVisibility();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      disconnect();
    };
  }, []);

  return (
    <div className="mx-auto mb-3.5 w-full max-w-[520px]">
      <div className="flex aspect-[412/96] items-center justify-center overflow-hidden rounded-2xl">
        {picture ? (
          <img src={picture} alt="Polymarket price to beat and current price" className="h-full w-full" />
        ) : (
          <p className="panel w-full px-4 py-3 text-center text-[13px] text-slate-500">Polymarket price: {message}</p>
        )}
      </div>
      {picture ? (
        <p className={cx("mt-1 text-center text-[11.5px]", info.startsWith("STUCK") ? "text-down" : "text-slate-500")}>{info}</p>
      ) : null}
    </div>
  );
}
