"""Time remaining is measured in seconds. Keep unrounded values for decisions."""
from math import isfinite, sqrt

PROFILES = ("v1", "smooth", "normal55", "normal6", "early75", "very13")
KNOTS = ((10, 5), (100, 5), (120, 5.5), (145, 6.25), (160, 7),
         (180, 8), (200, 9), (210, 11), (300, 12), (450, 12))
CHANGES = {"normal55": ("NORMAL", 5.5), "normal6": ("NORMAL", 6),
           "early75": ("EARLY", 7.5), "very13": ("VERY_EARLY", 13)}


def threshold(profile, seconds):
    if profile not in PROFILES or not isfinite(seconds):
        raise ValueError("invalid profile or time")
    if not 10 < seconds <= 450:
        return None
    route, minimum = next((name, floor) for limit, name, floor in (
        (145, "NORMAL", 5), (200, "EARLY", 8),
        (210, "EARLY_CONFIRMATION", 11), (450, "VERY_EARLY", 12)
    ) if seconds <= limit)
    if profile == "smooth":
        for (a, low), (b, high) in zip(KNOTS, KNOTS[1:]):
            if seconds <= b:
                minimum = low + (high-low)*(seconds-a)/(b-a)
                break
    elif profile in CHANGES and route == CHANGES[profile][0]:
        minimum = CHANGES[profile][1]
    return route, minimum


def evaluate(profile, price, target, seconds):
    if not all(isfinite(v) and v > 0 for v in (price, target)):
        raise ValueError("invalid BTC price")
    rule = threshold(profile, seconds)
    if rule is None:
        return None
    route, need = rule
    distance = price-target
    score = abs(distance)/sqrt(seconds)
    return dict(route=route, seconds=seconds, price=price, distance=distance,
                side="UP" if distance > 0 else "DOWN" if distance < 0 else "FLAT",
                score=score, need=need, eligible=score >= need)
