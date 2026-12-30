"""V6 paper only. Share V5's decision unless its final reference was stale."""
from math import isfinite

import v5
from gates import inspect_s5
from score import evaluate
from zone import inspect_zone

PLAN = "v6_forward"


def lookup(feed, last):
    return feed.read(feed.SIGNALS, """
        SELECT published,signal,cb_move,lead,cb_age_ms,brti_age_ms,brti_price
        FROM signals WHERE published=? LIMIT 2""", (last[0],))


def preflight(feed, last):
    """Check reader/schema compatibility without requiring a trade."""
    matches = lookup(feed, last)
    if len(matches) != 1 or tuple(matches[0][:6]) != tuple(last):
        raise SystemExit("V6 S5 row missing or ambiguous")
    price = matches[0][6]
    if not (type(price) in (int, float) and isfinite(price) and 100 < price < 1e9):
        raise SystemExit("V6 S5 price unavailable")
    print("V6 local S5 price lookup OK")


def fallback(feed, e, market, rows, signals, quote, clock, limit, audit):
    start, at = e["start"], e["at"]
    if quote["received"] < start or quote["received"] > at:
        return "UNKNOWN_QUOTE"
    if e["book_study"]["reason"] != "FULL":
        return "NO_FULL_BOOK"
    if any(x[0] > at for x in signals):
        return "UNKNOWN_S5"
    live = [x for x in signals if start <= x[0] <= at]
    detail = inspect_s5(live, start, at, e["first"]["side"])
    audit["s5"] = detail
    if detail["status"] not in ("PASS", "WARNING"):
        return "UNKNOWN_S5"

    # Fetch the price for the exact last observation V1 already saw. Never
    # move the cutoff forward, or use an older row if the last row is bad.
    last = live[-1]
    matches = lookup(feed, last)
    if len(matches) != 1 or tuple(matches[0][:6]) != tuple(last):
        return "UNKNOWN_S5_ROW"
    price = matches[0][6]
    if not (type(price) in (int, float) and isfinite(price) and 100 < price < 1e9
            and 0 <= last[5] <= 1000):
        return "INVALID_S5_PRICE"
    ts = last[0] - last[5]/1000
    audit.update(published=last[0], source_time=ts, age=at-ts, price=price)
    if not (rows[-1][0] < ts <= last[0] <= at and 0 <= at-ts <= limit):
        return "STALE_S5"
    left = market["close"] - at
    final = evaluate("v1", price, market["target"], left)
    if not final:
        return "LATE"
    extended = [*rows, (ts, price)]
    zone = inspect_zone(extended, market["target"], market["opened"], at, left)
    candidate = dict(e, stop=None, final=final, price_age=at-ts, zone=zone, s5_detail=detail)
    result = v5.decision(candidate, market, extended, live)
    audit.update(final=final, zone=candidate.get("v5_zone"))
    done = clock()
    audit["checked_at"] = done
    if not (at <= done and done-e["book_received"] <= .35
            and done-start <= 6.25 and market["close"]-done > 10):
        return "LATE"
    return result


def record(feed, e, market, rows, signals, quote, clock, limit):
    plans = e["plans"]
    plans[PLAN] = plans[v5.PLAN]
    if not (plans[v5.PLAN] == "UNKNOWN_DATA" and e.get("stop") == "UNKNOWN_DATA"
            and e.get("price_age", 0) > limit):
        return
    audit = e["v6_fallback"] = {"original_age": e["price_age"]}
    try:
        plans[PLAN] = fallback(feed, e, market, rows, signals, quote, clock, limit, audit)
    except Exception as exc:
        # An unavailable local S5 table must never invalidate the shared review.
        plans[PLAN] = "UNKNOWN_V6_" + type(exc).__name__
    audit["decision"] = plans[PLAN]


def report(rows, pnl):
    v5.report(rows, pnl, PLAN, "V6 PAPER")
    attempts = [row for row in rows if "v6_fallback" in row[1].get("v1", {})]
    v5.report(attempts, pnl, PLAN, "V6 FALLBACK")
