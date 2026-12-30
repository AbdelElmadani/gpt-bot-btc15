"""Frozen V5 paper comparison. No exchange writes or independent feed reads."""
from collections import Counter
from decimal import Decimal as D, ROUND_CEILING
from gates import inspect_s5
from zone import window

PLAN = "v5_forward"


def decision(e, market, rows, signals):
    # Reuse the V1 clock, including its initial guard, final quote and age checks.
    stop = e.get("stop")
    if stop and stop != "RECHECK":
        return stop
    f = e["final"]
    side = e["first"]["side"]
    if f["side"] != side or f["score"] < .98 * f["need"]:
        return "RECHECK"
    if e["book_study"]["reason"] != "FULL":
        return "NO_FULL_BOOK"
    if len(e["calm"]) != 2 or any(x not in ("GREEN", "RED") for x in e["calm"]):
        return "UNKNOWN_CALM"
    start, at = e["start"], e["at"]
    # Preserve the original reference coverage control used for the replay.
    if e["zone"]["flags"]["route_pair"] is None:
        return "UNKNOWN_ORANGE"
    seconds = 300 if market["close"] - at <= 145 else 240
    zone = window(rows, market["target"], market["opened"], at, seconds)
    e["v5_zone"] = zone
    if zone is None:
        return "UNKNOWN_ORANGE"
    if zone["confirmed"]:
        return "ORANGE"
    detail = e.get("s5_detail")
    if detail is None:
        detail = inspect_s5([x for x in signals if start <= x[0] <= at], start, at, side)
    e["v5_s5"] = detail
    if detail["status"] not in ("PASS", "WARNING"):
        return "UNKNOWN_S5"
    return "PAPER_BUY"


def position(ask):
    """Model a direct-member single taker fill at a $100 all-in cap."""
    p = D(str(ask))
    if not D(".5") <= p < 1:
        raise ValueError("invalid ask")
    for qty in range(int(100 / p), 0, -1):
        cost = qty * p
        fee = (D(".07") * cost * (1-p)).quantize(D(".000001"), rounding=ROUND_CEILING)
        debit = (cost + fee).quantize(D(".0001"), rounding=ROUND_CEILING)
        if debit <= 100:
            return qty, debit, debit-cost
    raise ValueError("no affordable quantity")


def report(rows, pnl, plan=PLAN, label="V5 PAPER"):
    if not any(plan in events.get("v1", {}).get("plans", {}) for _, events, _ in rows):
        return
    for gaps in (False, True):
        counts = Counter()
        net = fees = peak = drawdown = D(0)
        gross = 0
        for ticker, events, outcome in rows:
            e = events.get("v1", {})
            action = e.get("plans", {}).get(plan, e.get("stop", "OPEN_OR_UNAVAILABLE"))
            if action is None or bool(e.get("misses")) != gaps:
                continue
            if action != "PAPER_BUY":
                counts[action] += 1
                continue
            if outcome not in ("yes", "no"):
                counts["PENDING"] += 1
                continue
            qty, debit, fee = position(e["ask"])
            won = (e["first"]["side"] == "UP") == (outcome == "yes")
            counts["WIN" if won else "LOSS"] += 1
            gross += pnl(e, outcome)
            fees += fee
            net += (qty if won else 0) - debit
            peak = max(peak, net)
            drawdown = max(drawdown, peak - net)
        if counts:
            print(label, "GAPS" if gaps else "CLEAN", dict(counts),
                  "reference_gross", round(gross, 2), "modeled_fees", fees,
                  "whole_contract_net", net, "max_settled_drawdown", drawdown)
