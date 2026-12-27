"""Shared checks for the paper study."""
from math import isfinite

from calm import EXTRA, controls
from zone import VARIANTS, window

STAKE = 100
PLANS = ("score_only", "orange", "orange_calm", *VARIANTS[1:], *EXTRA)


def orange(rows, target, opened, at):
    stats = window(rows, target, opened, at)
    return stats["nearest"] if stats else None


def inspect_s5(signals, start, at, side):
    info = dict(status="UNKNOWN_S5", count=len(signals), duration=at-start)
    if side not in ("UP","DOWN") or not 5 <= at-start <= 6.25:
        return dict(info, reason="timing_or_side")
    if len(signals) < 8*(at-start):
        return dict(info, reason="density")
    direction = -1 if side == "UP" else 1
    against = "DOWN_WARNING" if side == "UP" else "UP_WARNING"
    prev = None
    gap = 0
    hits = 0
    for row in signals:
        if not isinstance(row, (list,tuple)) or len(row) != 6:
            return dict(info, reason="shape")
        t, label, move, lead, age, ref_age = row
        if (not all(type(v) in (int, float) and isfinite(v)
                    for v in (t, move, lead, age, ref_age))
                or not start <= t <= at or not -100 <= age <= 750
                or not -100 <= ref_age <= 1000
                or label not in ("NEUTRAL", "UP_WARNING", "DOWN_WARNING")):
            return dict(info, reason="invalid_or_stale")
        if prev is not None and t <= prev:
            return dict(info, reason="order")
        gap = max(gap, t-(start if prev is None else prev))
        prev = t
        if label == against and direction*move >= 5 and direction*lead >= 10:
            hits += 1
            if hits == 1:
                info.update(first_s=t-start, move=move, lead=lead)
    info.update(max_gap=max(gap, at-prev), hits=hits)
    if info["max_gap"] > .35:
        return dict(info, reason="gap")
    return dict(info, status="WARNING" if hits else "PASS")


def s5(signals, start, at, side):
    return inspect_s5(signals, start, at, side)["status"]


def decisions(event):
    common = event.get("stop")
    if common:
        return dict.fromkeys(PLANS, common)
    near = event["nearest"]
    zone = "UNKNOWN_ORANGE" if near is None else "ORANGE" if near <= 22 else None
    calm = event["calm"]
    block = "UNKNOWN_CALM" if "UNKNOWN" in calm else "CALM" if calm != ["GREEN"]*2 else None
    last = event["s5"] if event["s5"] != "PASS" else "PAPER_BUY"
    result = {"score_only": last, "orange": zone or last,
              "orange_calm": zone or block or last}
    for name in VARIANTS[1:]:
        hit = event.get("zone", {}).get("flags", {}).get(name)
        result[name] = "UNKNOWN_ORANGE" if hit is None else "ORANGE" if hit else last
    result.update(controls(result["route_pair"], calm))
    return result
