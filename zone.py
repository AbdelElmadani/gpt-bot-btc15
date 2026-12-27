"""Orange research, computed once at final review. Never read post-review prices."""
from math import isfinite

VARIANTS = ("orange", "edge_pair", "route_window", "route_pair")


def window(rows, target, opened, at, seconds=420):
    if not all(isfinite(x) for x in (target, opened, at, seconds)) or target <= 0:
        return None
    start = max(opened+90, at-seconds)
    points = [(t, p) for t, p in rows if start <= t <= at]
    if not points or points[0][0]-start > 1.5 or at-points[-1][0] > 1.5:
        return None
    if any(not isfinite(p) or p <= 0 for _, p in points):
        return None
    values = [(t, round(p*100)-round(target*100)) for t, p in points]
    pair = crossed = uncertain = False
    for (t, a), (u, b) in zip(values, values[1:]):
        gap = u-t
        if not 0 < gap <= 2.01:
            return None
        crossed |= a*b < 0
        if min(abs(a), abs(b)) <= 2200 and not .5 <= gap <= 1.5:
            uncertain = True
        if max(abs(a), abs(b)) <= 2200 and .5 <= gap <= 1.5:
            pair = True
    near = min(abs(v) for _, v in values)
    # Never waive a current hit, a deep approach, a crossing, or ambiguous timing.
    confirmed = (near <= 2000 or pair or abs(values[-1][1]) <= 2200
                 or (near <= 2200 and (crossed or uncertain or abs(values[0][1]) <= 2200)))
    return dict(nearest=near/100, touch=near <= 2200, confirmed=confirmed,
                pair=pair, hits=sum(abs(v)<=2200 for _, v in values),
                crossed=crossed, uncertain=uncertain, samples=len(values), start=start)


def inspect_zone(rows, target, opened, at, left):
    full = window(rows, target, opened, at)
    short = window(rows, target, opened, at, 360) if left > 145 else full
    # Require reference coverage even for shorter variants.
    flags = {}
    for name, stats, field in (
        ("orange", full, "touch"), ("edge_pair", full, "confirmed"),
        ("route_window", short, "touch"), ("route_pair", short, "confirmed")
    ):
        flags[name] = stats[field] if full and stats else None
    return dict(full=full, routed=short, flags=flags)
