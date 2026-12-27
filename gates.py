"""Shared checks for the paper study."""
from math import isfinite

from calm import EXTRA, controls
from zone import VARIANTS, window

STAKE = 100
PLANS = ("score_only", "orange", "orange_calm", *VARIANTS[1:], *EXTRA)


def orange(rows, target, opened, at):
    stats = window(rows, target, opened, at)
    return stats["nearest"] if stats else None


def s5(signals, start, at, side):
    if not 5 <= at-start <= 6.25 or len(signals) < 8*(at-start):
        return "UNKNOWN_S5"
    direction = -1 if side == "UP" else 1
    against = "DOWN_WARNING" if side == "UP" else "UP_WARNING"
    prev = None
    adverse = False
    for t, label, move, lead, age, ref_age in signals:
        if (not all(isinstance(v, (int, float)) and isfinite(v)
                    for v in (t, move, lead, age, ref_age))
                or not start <= t <= at or not -100 <= age <= 750
                or not -100 <= ref_age <= 1000
                or label not in ("NEUTRAL", "UP_WARNING", "DOWN_WARNING")
                or (t-start > .35 if prev is None else not 0 < t-prev <= .35)):
            return "UNKNOWN_S5"
        prev = t
        if label == against and direction*move >= 5 and direction*lead >= 10:
            adverse = True
    if at-prev > .35:
        return "UNKNOWN_S5"
    return "WARNING" if adverse else "PASS"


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
