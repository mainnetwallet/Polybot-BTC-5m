"""Which Auto Trade filters help? Simulate one buy per logged market, with and without each filter.

Run from the repo root:   .venv/bin/python scripts/autotrade_filter_report.py [data/autotrade_features.csv]

For every market the first moment the price rules match is bought (first entry only) and held until the bid
reaches the sell price, or else to settlement. Winners come from the log's WINNER rows, then the bot's database.
Markets without a known winner are left out (keeping only the ones that hit the sell price would flatter the result).
Entry fee is included (PAPER_FEE_RATE); slippage, missed fills and the sell fee are NOT.
A filter switched off (or set to 0) while logging recorded no vetoes, so it cannot be judged.
"""
from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import create_engine, text  # noqa: E402

from app.autotrade.config import AutoTradeEnv  # noqa: E402
from app.config.settings import Settings  # noqa: E402
from app.strategy.hint import taker_fee_per_share  # noqa: E402

FILTERS = ("CRASH_GUARD", "FLIP_GUARD", "CHOP_GUARD", "JUMP_GUARD", "SPREAD_TOO_WIDE", "Z_TOO_LOW", "VOL_SPIKE",
           "NO_BTC_DATA", "GAP_TOO_SMALL", "GAP_TREND_AGAINST")


def load(path: Path) -> tuple[dict[str, list[dict]], dict[str, str]]:
    markets: dict[str, list[dict]] = defaultdict(list)
    winners: dict[str, str] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("reason") == "WINNER":
                winners[row["market_id"]] = row["winner"]
            elif row.get("side") in ("UP", "DOWN"):
                markets[row["market_id"]].append(row)
    return markets, winners


def database_winners(url: str) -> dict[str, str]:
    try:
        with create_engine(url).connect() as conn:
            rows = conn.execute(text("select market_id, resolved_outcome from markets where resolved_outcome is not null"))
            return {market_id: str(value).upper() for market_id, value in rows}
    except Exception:  # no database yet: the log's own winner rows are enough
        return {}


def first_entry(rows: list[dict], allows) -> int | None:
    return next((i for i, r in enumerate(rows) if r["would_buy_ignoring_filters"] == "1" and allows(r)), None)


def trade_pnl(rows: list[dict], index: int, winner: str, sell: float, amount: float, fee_rate: float,
              fee_exponent: float, stop_pct: float = 0.0) -> float:
    entry = rows[index]
    ask = float(entry["ask"])
    shares = amount / ask
    cost = amount + shares * taker_fee_per_share(ask, fee_rate, fee_exponent)
    for row in rows[index + 1:]:
        if row["side"] != entry["side"] or not row["bid"]:
            continue
        bid = float(row["bid"])
        if bid >= sell - 1e-9:
            return shares * sell - cost
        if stop_pct > 0 and bid <= ask * (1 - stop_pct / 100) + 1e-9:
            return shares * bid - cost  # sold at the bid that was seen, which may be below the stop level
    return (shares if winner == entry["side"] else 0.0) - cost


def variants() -> list[tuple[str, object]]:
    def only(name):
        return lambda r: name not in r["vetoes"].split("|")

    return [("no filters", lambda r: True), *[(f"only {n}", only(n)) for n in FILTERS],
            ("all filters (as run)", lambda r: r["reason"] == "OK_BUY")]


def report(markets, winners, sell: float, amount: float, fee_rate: float, fee_exponent: float, stop_pct: float = 0.0) -> dict:
    known = {m: rows for m, rows in markets.items() if winners.get(m) in ("UP", "DOWN")}
    results, blocked = {}, {name: [0, 0] for name in FILTERS}  # name -> [losers blocked, winners blocked]
    for name, allows in variants():
        pnl = []
        for market_id, rows in known.items():
            index = first_entry(rows, allows)
            if index is not None:
                pnl.append(trade_pnl(rows, index, winners[market_id], sell, amount, fee_rate, fee_exponent, stop_pct))
        results[name] = (len(pnl), sum(p > 0 for p in pnl), sum(pnl))
    for market_id, rows in known.items():
        index = first_entry(rows, lambda r: True)
        if index is None:
            continue
        won = trade_pnl(rows, index, winners[market_id], sell, amount, fee_rate, fee_exponent, stop_pct) > 0
        for name in rows[index]["vetoes"].split("|"):
            if name in blocked:
                blocked[name][int(won)] += 1
    return {"markets": len(known), "skipped": len(markets) - len(known), "results": results, "blocked": blocked}


def main(argv: list[str] | None = None) -> int:
    cfg, settings = AutoTradeEnv(), Settings()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("log", nargs="?", default=cfg.feature_log_file or "data/autotrade_features.csv")
    parser.add_argument("--sell-price", type=float, default=cfg.sell_price)
    parser.add_argument("--amount", type=float, default=cfg.trade_amount_usdc)
    args = parser.parse_args(argv)
    path = Path(args.log)
    if not path.is_absolute() and not path.exists():
        path = ROOT / path
    if not path.exists():
        print(f"no feature log at {path}: run Auto Trade for a while first (AT_FEATURE_LOG_FILE must not be empty)")
        return 1
    markets, winners = load(path)
    winners = {**database_winners(settings.database_url), **winners}
    out = report(markets, winners, args.sell_price, args.amount, settings.paper_fee_rate, settings.paper_fee_exponent,
                 cfg.stop_loss_pct)
    if not out["markets"]:
        print("no logged market has a known winner yet")
        return 1
    print(f"{out['markets']} resolved markets ({out['skipped']} without a winner left out)\n")
    print(f"{'variant':24}{'trades':>7}{'win rate':>10}{'PnL USDC':>11}")
    for name, (trades, wins, total) in out["results"].items():
        rate = f"{wins / trades:.1%}" if trades else "-"
        print(f"{name:24}{trades:7d}{rate:>10}{total:+11.3f}")
    print(f"\nOf the unfiltered first buys, what each filter would have blocked:\n{'filter':24}{'losers':>7}{'winners':>9}")
    for name, (losers, wins) in out["blocked"].items():
        print(f"{name:24}{losers:7d}{wins:9d}")
    print("\nOne avoided loser is worth many missed winners at these prices: judge by PnL, not by counts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
