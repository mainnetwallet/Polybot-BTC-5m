"""Calibration log (G6) and the filter report (scenario 14j)."""

from __future__ import annotations

import csv
import importlib.util
from pathlib import Path

from app.autotrade.config import AutoTradeConfig
from app.autotrade.engine import Snapshot, decide
from app.autotrade.featurelog import FeatureLog
from app.autotrade.state import MarketState

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "autotrade_filter_report.py"


def _report():
    spec = importlib.util.spec_from_file_location("autotrade_filter_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _decision(cfg, now, up_ask, up_bid):
    state = MarketState()
    state.reset("m1")
    for side, ask, bid in (("UP", up_ask, up_bid), ("DOWN", 0.08, 0.07)):
        state.observe(side, now, ask, bid, cfg)
    return decide(state, Snapshot(now=now, seconds_left=60, bids={"UP": up_bid, "DOWN": 0.07}), cfg)


def test_rows_once_per_second_and_one_winner(tmp_path):
    cfg = AutoTradeConfig(feature_log_file=str(tmp_path / "f.csv"))
    log = FeatureLog(lambda: cfg)
    decision = _decision(cfg, 1000.0, 0.91, 0.90)
    log.record("m1", 1000.0, 121, decision)  # earlier than window + 20: nothing
    log.record("m1", 1000.1, 60, decision)
    log.record("m1", 1000.6, 60, decision)  # same second: skipped
    log.winner("unknown", "UP", 1001)
    log.winner("m1", "Up", 1001)
    log.winner("m1", "Up", 1002)
    rows = list(csv.DictReader((tmp_path / "f.csv").open()))
    assert [(r["side"], r["reason"]) for r in rows] == [("UP", "NO_HISTORY"), ("DOWN", "ASK_BELOW_MIN"), ("", "WINNER")]
    assert rows[0]["would_buy_ignoring_filters"] == "1" and "NO_BTC_DATA" in rows[0]["vetoes"]
    assert rows[2]["winner"] == "UP"


def test_empty_path_is_off_and_errors_never_raise(tmp_path):
    off = AutoTradeConfig(feature_log_file="")
    FeatureLog(lambda: off).record("m1", 1000.0, 60, _decision(off, 1000.0, 0.91, 0.90))
    bad = AutoTradeConfig(feature_log_file=str(tmp_path))  # a directory
    FeatureLog(lambda: bad).record("m1", 1000.0, 60, _decision(bad, 1000.0, 0.91, 0.90))


def test_report_compares_filtered_and_unfiltered(tmp_path, capsys):
    def row(market, side, ask, bid, vetoes, reason):
        return {"market_id": market, "side": side, "ask": ask, "bid": bid, "vetoes": vetoes,
                "reason": reason, "would_buy_ignoring_filters": "1", "winner": ""}

    def won(market, side):
        return {"market_id": market, "side": "", "reason": "WINNER", "winner": side}

    rows = [
        row("a", "UP", "0.92", "0.91", "CHOP_GUARD", "CHOP_GUARD"), won("a", "DOWN"),  # filter avoids a loser
        row("b", "UP", "0.91", "0.90", "", "OK_BUY"), won("b", "UP"),
        row("c", "UP", "0.90", "0.89", "", "OK_BUY"),  # no winner: left out
    ]
    path = tmp_path / "f.csv"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    module = _report()
    markets, winners = module.load(path)
    out = module.report(markets, winners, 0.98, 2.0, 0.0, 1.0)
    assert (out["markets"], out["skipped"]) == (2, 1)
    assert out["results"]["no filters"][:2] == (2, 1)
    assert out["results"]["all filters (as run)"][:2] == (1, 1)
    assert out["blocked"]["CHOP_GUARD"] == [1, 0]
    assert module.main([str(path)]) == 0
    assert "all filters (as run)" in capsys.readouterr().out


def test_log_file_with_an_older_header_is_kept_and_a_new_one_started(tmp_path):
    path = tmp_path / "f.csv"
    path.write_text("timestamp,market_id,reason\nold,m0,OK_BUY\n", encoding="utf-8")
    cfg = AutoTradeConfig(feature_log_file=str(path))
    FeatureLog(lambda: cfg).record("m1", 1000.1, 60, _decision(cfg, 1000.0, 0.91, 0.90))
    rows = list(csv.DictReader(path.open(newline="", encoding="utf-8")))
    assert rows and "gap_trend" in rows[0] and all(r["market_id"] == "m1" for r in rows)
    old = [p for p in tmp_path.iterdir() if p != path]
    assert len(old) == 1 and "old,m0" in old[0].read_text(encoding="utf-8")
