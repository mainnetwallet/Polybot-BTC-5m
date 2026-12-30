import { useCallback, useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { Modal } from "../Modal";
import { canCapture, saveCrop, startShare, stopShare, usePolymarketCrop, type Crop } from "../../hooks/usePolymarketCrop";
import { cx } from "../../lib/format";

/** The price moves all the time: a picture unchanged this long means the page froze. */
const STUCK_SECONDS = 8;
const MAX_WIDTH = 300;
const MAX_HEIGHT = 96;

const LINK = "text-[11px] font-semibold text-slate-400 underline-offset-2 hover:text-slate-100 hover:underline";

function useStreamVideo(stream: MediaStream | null) {
  const [video, setVideo] = useState<HTMLVideoElement | null>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });

  useEffect(() => {
    if (!video) return;
    const measure = () => setSize({ w: video.videoWidth, h: video.videoHeight });
    video.addEventListener("loadedmetadata", measure);
    video.addEventListener("resize", measure);
    video.srcObject = stream;
    video.play().catch(() => undefined);
    return () => {
      video.removeEventListener("loadedmetadata", measure);
      video.removeEventListener("resize", measure);
    };
  }, [video, stream]);

  return { video, ref: useCallback((node: HTMLVideoElement | null) => setVideo(node), []), size };
}

/** Seconds since the cropped area last changed. */
function useUnchangedSeconds(video: HTMLVideoElement | null, crop: Crop | null, stream: MediaStream | null) {
  const [seconds, setSeconds] = useState(0);

  useEffect(() => {
    setSeconds(0);
    if (!video || !crop || !stream) return;
    const canvas = document.createElement("canvas");
    canvas.width = 200;
    canvas.height = 64;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    let last = "";
    let changed = Date.now();
    const timer = window.setInterval(() => {
      const { videoWidth: w, videoHeight: h } = video;
      if (!context || !w || !h) return;
      context.drawImage(video, crop.x * w, crop.y * h, crop.w * w, crop.h * h, 0, 0, canvas.width, canvas.height);
      const now = canvas.toDataURL();
      if (now !== last) {
        last = now;
        changed = Date.now();
      }
      setSeconds(Math.floor((Date.now() - changed) / 1000));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [video, crop, stream]);

  return seconds;
}

/** Drag a box over the shared page to say which part the dashboard shows. */
function AreaPicker({ stream, onDone }: { stream: MediaStream; onDone: () => void }) {
  const { ref } = useStreamVideo(stream);
  const start = useRef<{ x: number; y: number } | null>(null);
  const [box, setBox] = useState<Crop | null>(null);

  const point = (event: PointerEvent<HTMLDivElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const clamp = (value: number) => Math.min(1, Math.max(0, value));
    return { x: clamp((event.clientX - rect.left) / rect.width), y: clamp((event.clientY - rect.top) / rect.height) };
  };

  const drag = (event: PointerEvent<HTMLDivElement>) => {
    const from = start.current;
    if (!from) return;
    const to = point(event);
    setBox({ x: Math.min(from.x, to.x), y: Math.min(from.y, to.y), w: Math.abs(to.x - from.x), h: Math.abs(to.y - from.y) });
  };

  const usable = box !== null && box.w > 0.02 && box.h > 0.01;

  return (
    <Modal
      open
      onClose={onDone}
      title="Select the price row"
      subtitle="Drag a box around “Price to beat” and “Current price”."
      maxWidth="max-w-3xl"
      footer={
        <button
          type="button"
          className="btn btn-primary"
          disabled={!usable}
          onClick={() => {
            if (box) saveCrop(box);
            onDone();
          }}
        >
          Use this area
        </button>
      }
    >
      <div className="flex justify-center">
        <div
          className="relative inline-block cursor-crosshair touch-none select-none"
          onPointerDown={(event) => {
            event.currentTarget.setPointerCapture(event.pointerId);
            start.current = point(event);
            setBox(null);
          }}
          onPointerMove={drag}
          onPointerUp={(event) => {
            drag(event);
            start.current = null;
          }}
        >
          <video ref={ref} muted playsInline className="block max-h-[60vh] max-w-full" />
          {box ? (
            <span
              className="pointer-events-none absolute border-2 border-amber bg-amber/10"
              style={{ left: `${box.x * 100}%`, top: `${box.y * 100}%`, width: `${box.w * 100}%`, height: `${box.h * 100}%` }}
            />
          ) : null}
        </div>
      </div>
    </Modal>
  );
}

/**
 * Polymarket's own price row, cropped live out of the tab the viewer shares from this browser. Display only.
 * `fallback` is what shows until there is a shared tab and a selected area.
 */
export function PolymarketRow({ fallback, extra }: { fallback: ReactNode; extra: ReactNode }) {
  const { stream, crop, error } = usePolymarketCrop();
  const { video, ref, size } = useStreamVideo(stream);
  const [picking, setPicking] = useState(false);
  const unchanged = useUnchangedSeconds(video, crop, stream);
  const stuck = unchanged >= STUCK_SECONDS;

  // a first share has no saved area yet: ask for it straight away
  useEffect(() => {
    if (stream && !crop) setPicking(true);
    if (!stream) setPicking(false);
  }, [stream, crop]);

  const aspect = crop && size.w && size.h ? (crop.w * size.w) / (crop.h * size.h) : null;

  return (
    <>
      {stream && crop ? (
        <>
          <div
            className={cx("relative max-w-full overflow-hidden rounded-xl ring-1", stuck ? "ring-down" : "ring-white/10")}
            style={aspect ? { width: Math.min(MAX_WIDTH, MAX_HEIGHT * aspect), aspectRatio: aspect } : { width: 0 }}
          >
            <video
              ref={ref}
              muted
              playsInline
              aria-label="Polymarket price to beat and current price"
              className="absolute max-w-none"
              style={{ width: `${100 / crop.w}%`, left: `${(-crop.x / crop.w) * 100}%`, top: `${(-crop.y / crop.h) * 100}%` }}
            />
          </div>
          <div className="flex min-w-0 flex-1 flex-col items-start gap-1">
            {extra}
            {stuck ? (
              <span className="text-[11px] text-down">STUCK {unchanged}s: do not trade on this picture</span>
            ) : null}
            <span className="flex gap-3">
              <button type="button" className={LINK} onClick={() => setPicking(true)}>
                Change area
              </button>
              <button type="button" className={LINK} onClick={stopShare}>
                Stop sharing
              </button>
            </span>
          </div>
        </>
      ) : (
        <>
          {fallback}
          {extra}
          {!canCapture ? null : stream ? (
            <button type="button" className={LINK} onClick={() => setPicking(true)}>
              Select the price row
            </button>
          ) : (
            <button
              type="button"
              className={LINK}
              onClick={() => void startShare()}
              title="First open the round with the Polymarket button, then pick that tab here"
            >
              Show Polymarket row here
            </button>
          )}
          {error ? <span className="text-[11px] text-down">{error}</span> : null}
        </>
      )}
      {picking && stream ? <AreaPicker stream={stream} onDone={() => setPicking(false)} /> : null}
    </>
  );
}
