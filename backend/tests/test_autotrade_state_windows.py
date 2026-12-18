"""The bisect based price windows must give exactly what the plain scan of the old code gave."""

import random

from app.autotrade.state import EPS, STEP, SideState


def ref_asks(samples, now, seconds):
    out = []
    for t, ask in reversed(samples):
        if t > now + EPS:
            continue
        out.append((t, ask))
        if t <= now - seconds + EPS:
            break
    return out[::-1]


def ref_grid(samples, now, seconds):
    rows = ref_asks(samples, now, seconds)
    if not rows:
        return []
    out, i = [], 0
    for k in range(int(seconds / STEP), -1, -1):
        t = now - k * STEP
        if t < rows[0][0] - EPS:
            continue
        while i + 1 < len(rows) and rows[i + 1][0] <= t + EPS:
            i += 1
        out.append(rows[i][1])
    return out


def build(seed, count, trim_every=0):
    rng = random.Random(seed)
    side, ref, now = SideState(), [], 100.0
    for n in range(count):
        now += rng.choice([0.0, 0.01, 0.05, 0.2, 0.5, 1.3])  # equal timestamps happen on a busy book
        ask = round(rng.choice([0.5, 0.6, 0.81, 0.85, 0.9, 0.93]) + rng.choice([0, 0.01, -0.01]), 4)
        side.samples.append((now, ask, ask - 0.01))
        ref.append((now, ask))
        if trim_every and n % trim_every == 0:
            side.samples.trim(now - 20)
            while len(ref) > 1 and ref[1][0] < now - 20:
                ref.pop(0)
    return side, ref, now


def test_windows_match_the_plain_scan():
    for seed in range(40):
        side, ref, now = build(seed, 300, trim_every=7)
        for probe in (now, now - 0.3, now - 2.0, now - 11.0, now - 50.0, now + 1.0):
            for seconds in (0.5, 3.0, 10.0, 30.0):
                assert side.asks(probe, seconds) == ref_asks(ref, probe, seconds)
                assert side.grid(probe, seconds) == ref_grid(ref, probe, seconds)
                rows = ref_asks(ref, probe, seconds)
                assert side.max_ask(probe, seconds) == (max(a for _, a in rows) if rows else None)
                for level in (0.55, 0.8, 0.9, 0.95):
                    hits = [t for t, a in rows if a >= level]
                    assert side.last_at_or_above(probe, seconds, level) == (hits[-1] if hits else None)


def test_trim_compacts_without_changing_reads():
    side, ref, now = build(1, 6000, trim_every=1)
    assert len(side.samples) == len(ref)
    assert side.samples[0] == (ref[0][0], ref[0][1], ref[0][1] - 0.01)
    assert side.samples[-1][0] == now
    assert side.asks(now, 10.0) == ref_asks(ref, now, 10.0)
    assert len(side.samples.times) < 6000  # old samples were really released
