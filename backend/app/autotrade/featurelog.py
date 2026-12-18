"""Calibration log (spec G6): one CSV row per second per side, plus one WINNER row per logged market.

Only appends to a local file, never raises into the trading loop. scripts/autotrade_filter_report.py reads it.
"""

from __future__ import annotations

import csv
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from app.autotrade.config import AutoTradeConfig
from app.autotrade.engine import Decision
from app.autotrade.state import EPS, SIDES
from app.config.settings import ROOT_DIR

logger = logging.getLogger(__name__)

COLUMNS = (
    "timestamp", "market_id", "seconds_left", "side", "ask", "bid", "spread", "path", "er", "swings", "z",
    "gap_trend", "sigma_ratio", "jump", "crash", "flip", "vetoes", "reason", "would_buy_ignoring_filters", "winner",
)
EXTRA_SECONDS = 20  # start logging this long before the buy window opens


class FeatureLog:
    def __init__(self, config: Callable[[], AutoTradeConfig]) -> None:
        self._config = config
        self._last: tuple[str, int] | None = None
        self._markets: set[str] = set()  # logged and still waiting for a winner

    def _path(self) -> Path | None:
        text = self._config().feature_log_file.strip()
        if not text:
            return None
        path = Path(text)
        return path if path.is_absolute() else ROOT_DIR / path

    def record(self, market_id: str, now: float, seconds_left: float, decision: Decision) -> None:
        try:
            cfg = self._config()
            path = self._path()
            if path is None or not 0 < seconds_left <= cfg.window_seconds + EXTRA_SECONDS:
                return
            second = (market_id, int(now))
            if second == self._last:
                return
            rows = []
            for side in SIDES:
                m = decision.metrics.get(side)
                if not m or m.get("ask") is None:
                    continue
                would_buy = (
                    cfg.min_seconds_left < seconds_left <= cfg.window_seconds
                    and cfg.min_ask_at(0, seconds_left) - EPS <= m["ask"] <= cfg.max_ask_at(seconds_left) + EPS
                )
                rows.append({
                    "timestamp": _stamp(now), "market_id": market_id, "seconds_left": round(seconds_left, 1),
                    "side": side, **{k: m.get(k) for k in ("ask", "bid", "spread", "path", "er", "swings", "z", "gap_trend", "sigma_ratio")},
                    "jump": int(now < m["jump_until"]), "crash": int(now < m["crash_until"]),
                    "flip": int(now < m["flip_until"]), "vetoes": "|".join(m.get("vetoes", ())),
                    "reason": m.get("reason", ""), "would_buy_ignoring_filters": int(would_buy),
                })
            if rows:
                self._append(path, rows)
                self._last = second
                self._markets.add(market_id)
        except Exception:  # a calibration log must never disturb trading
            logger.warning("auto trade feature log failed", exc_info=True)

    def winner(self, market_id: str, outcome: str, now: float) -> None:
        try:
            path = self._path()
            if path is None or market_id not in self._markets:
                return
            self._append(path, [{"timestamp": _stamp(now), "market_id": market_id, "reason": "WINNER",
                                 "winner": str(outcome).upper()}])
            self._markets.discard(market_id)
        except Exception:
            logger.warning("auto trade feature log failed", exc_info=True)

    @staticmethod
    def _append(path: Path, rows: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists() or path.stat().st_size == 0
        if not new:
            with path.open(newline="", encoding="utf-8") as handle:
                header = next(csv.reader(handle), [])
            if tuple(header) != COLUMNS:  # an older file has other columns: keep it and start a new one
                stamp = int(path.stat().st_mtime)
                path.rename(path.with_name(f"{path.stem}.{stamp}{path.suffix}"))
                new = True
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS, restval="")
            if new:
                writer.writeheader()
            writer.writerows(rows)


def _stamp(now: float) -> str:
    return datetime.fromtimestamp(now, tz=timezone.utc).isoformat(timespec="milliseconds")
