"""Shared checks for the paper study."""
from math import isfinite

STAKE = 100
PLANS = ("score_only", "orange", "orange_calm")


def orange(rows, target, opened, at):
    start = max(opened+90, at-420)
    points = [(t, p) for t, p in rows if start <= t <= at]
    if not points or points[0][0]-start > 1.5 or at-points[-1][0] > 1.5:
        return None
    if any(not 0 < b[0]-a[0] <= 2.01 for a, b in zip(points, points[1:])):
        return None
    if any(not isfinite(p) or p <= 0 for _, p in points):
        return None
    return min(abs(round(p*100)-round(target*100)) for _, p in points)/100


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
    return {"score_only": last, "orange": zone or last,
            "orange_calm": zone or block or last}
