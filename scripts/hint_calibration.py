"""How good is the one-tap direction hint? Compare its logged probabilities with the real outcomes.

Run from the repo root:   .venv/bin/python scripts/hint_calibration.py   (Windows: .venv\\Scripts\\python.exe scripts\\hint_calibration.py)

The bot appends the hint to data/hint_checkpoints.csv once per round at 120/60/30/15 s left (HINT_LOG_FILE, empty = off).
This script joins those lines with the resolved outcome of each round (markets table of the bot's database) and prints,
for every checkpoint:
  * calibration: when the hint said 70-85 %, how often did that side really win?
  * Brier score (lower is better; always saying 50 % scores 0.25)
  * value: buying the best side at its logged ask, held to the end, net of the taker fee (average USDC per share)

Needs a few hundred resolved rounds before the numbers mean much (about one day of 5-minute rounds = 288).
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import create_engine, text  # noqa: E402

from app.config.settings import Settings  # noqa: E402
from app.strategy.hint import taker_fee_per_share  # noqa: E402

BUCKETS = ((0.5, 0.65), (0.65, 0.85), (0.85, 0.95), (0.95, 1.01))


def main() -> int:
    settings = Settings()
    log = Path(sys.argv[1] if len(sys.argv) > 1 else settings.hint_log_file)
    if not log.exists():
        print(f"no hint log at {log} yet: run the bot for a while (HINT_LOG_FILE must not be empty)")
        return 1
    engine = create_engine(settings.database_url)
    with engine.connect() as conn:
        rows = conn.execute(text("select market_id, resolved_outcome from markets where resolved_outcome is not null"))
        outcome = {market_id: str(value).upper() for market_id, value in rows}
    if not outcome:
        print("no resolved rounds in the database yet")
        return 1

    by_checkpoint: dict[int, list[dict]] = defaultdict(list)
    with log.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            won = outcome.get(row["market_id"])
            if won not in ("UP", "DOWN"):
                continue
            try:
                row["_up_won"] = 1.0 if won == "UP" else 0.0
                row["_p_up"] = float(row["p_up"])
                by_checkpoint[int(row["checkpoint"])].append(row)
            except (ValueError, KeyError):
                continue

    if not by_checkpoint:
        print("the hint log has no round that is resolved yet")
        return 1

    for checkpoint in sorted(by_checkpoint, reverse=True):
        rows = by_checkpoint[checkpoint]
        brier = sum((r["_p_up"] - r["_up_won"]) ** 2 for r in rows) / len(rows)
        print(f"\n== {checkpoint} s left: {len(rows)} rounds, Brier {brier:.4f} (50 % always = 0.2500)")
        print("  said          rounds   avg said   really won")
        for lo, hi in BUCKETS:
            sel = []
            for r in rows:
                p_lean = max(r["_p_up"], 1.0 - r["_p_up"])
                if lo <= p_lean < hi:
                    lean_won = r["_up_won"] if r["_p_up"] >= 0.5 else 1.0 - r["_up_won"]
                    sel.append((p_lean, lean_won))
            if sel:
                avg = sum(p for p, _ in sel) / len(sel)
                hit = sum(w for _, w in sel) / len(sel)
                print(f"  {lo:.2f}-{min(hi, 1.0):.2f}   {len(sel):6d}   {avg:8.1%}   {hit:9.1%}")

        pnl = []
        for r in rows:
            try:
                eu, ed = float(r["edge_up"]), float(r["edge_down"])
            except ValueError:
                continue
            side = "UP" if eu >= ed else "DOWN"
            edge = max(eu, ed)
            ask_text = r["up_ask"] if side == "UP" else r["down_ask"]
            if edge <= 0 or not ask_text:
                continue
            ask = float(ask_text)
            fee = taker_fee_per_share(ask, settings.paper_fee_rate, settings.paper_fee_exponent)
            won = r["_up_won"] if side == "UP" else 1.0 - r["_up_won"]
            pnl.append((1.0 - ask - fee) if won else -(ask + fee))
        if pnl:
            print(f"  buy the best side when its edge > 0: {len(pnl)} rounds, avg {sum(pnl) / len(pnl):+.4f} USDC per share (after fee)")
    print("\nNo slippage is included. A hint that is not clearly above 0 here after a few hundred rounds is no edge.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
