"""Read-only book analysis. Same continuous $100 paper sizing as the control."""
from collections import Counter
from decimal import Decimal, InvalidOperation

from gates import STAKE

CAPS = {"top": "0", "plus_1": ".001", "plus_2": ".002", "plus_5": ".005"}
BUDGET = Decimal(str(STAKE))


def number(value):
    try:
        v = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("non-numeric level") from exc
    if not v.is_finite() or not Decimal("1e-10") <= v <= 10**12:
        raise ValueError("invalid level")
    return v


def asks(payload, side):
    if not isinstance(payload, dict) or side not in ("UP", "DOWN"):
        raise ValueError("book or side")
    fp = "orderbook_fp" in payload
    book = payload.get("orderbook_fp" if fp else "orderbook")
    if not isinstance(book, dict):
        raise ValueError("missing orderbook")
    key = "no" if side == "UP" else "yes"
    dollars = fp or key+"_dollars" in book
    rows = book.get(key+"_dollars" if dollars else key)
    if not isinstance(rows, list):
        raise ValueError("missing price ladder")
    ladder = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise ValueError("malformed level")
        bid = number(row[0]) / (1 if dollars else 100)
        price = 1-bid
        if not 0 < price < 1 or price in ladder:
            raise ValueError("invalid or duplicated level")
        ladder[price] = number(row[1])
    return sorted(ladder.items())


def sweep(levels, increment):
    limit = levels[0][0]+Decimal(increment)
    left = BUDGET
    contracts = Decimal(0)
    used = 0
    for price, size in levels:
        if price > limit:
            break
        spent = min(left, price*size)
        contracts += spent/price
        left -= spent
        used += 1
        if left == 0:
            return dict(full=True, levels=used, worst=float(price),
                        avg=float(BUDGET/contracts), contracts=float(contracts),
                        upside=round(float(contracts-BUDGET), 2))
    return dict(full=False, levels=used, short_usd=float(left))


def measure(payload, side):
    levels = asks(payload, side)
    if not levels:
        return dict(reason="EMPTY", ask=None, size=0, ladder=[])
    price, size = levels[0]
    out = dict(ask=float(price), size=float(size), top_usd=float(price*size),
               ladder=[[str(p), str(n)] for p,n in levels])
    if price < Decimal(".5"):
        return dict(out, reason="ASK_GUARD")
    out["cases"] = {k:sweep(levels, cap) for k,cap in CAPS.items()}
    out["reason"] = "FULL" if out["cases"]["top"]["full"] else "THIN"
    return out


def needs_result(event):
    return (event.get("depth_control") == "PASS" and not event.get("misses")
            and event.get("stop") in (None, "DEPTH")
            and any(c["full"] for c in event["book_study"]["cases"].values()))


def depth_report(rows, profiles):
    print("Depth after route_pair + both Calm checks + S5 | gross paper USD")
    for name in profiles:
        counts = Counter()
        paired = []
        for _, events, result in rows:
            e = events.get(name, {})
            if e.get("misses") or e.get("stop") not in (None,"DEPTH"):
                counts[e.get("stop") or "GAPS"] += 1
                continue
            if e.get("depth_control") != "PASS":
                counts[e.get("depth_control","NO_REVIEW")] += 1
                continue
            book = e["book_study"]
            counts[book["reason"]] += 1
            if not needs_result(e):
                counts["no_full_case"] += 1
                continue
            if result not in ("yes","no"):
                counts["pending"] += 1
                continue
            win = (e["first"]["side"] == "UP") == (result == "yes")
            paired.append((win,book))
        print(name, dict(counts))
        print("model wins losses extra_W extra_L gross_USD delta_top avg_extra_price")
        for key in CAPS:
            trades = [(win,b) for win,b in paired if b["cases"][key]["full"]]
            added = [(win,b) for win,b in trades if not b["cases"]["top"]["full"]]
            def gross(group):
                return round(sum(b["cases"][key]["upside"] if win else -STAKE
                                 for win,b in group), 2)
            extra = [b["cases"][key]["avg"]-b["ask"] for _,b in added]
            print(key, sum(w for w,_ in trades), sum(not w for w,_ in trades),
                  sum(w for w,_ in added), sum(not w for w,_ in added),
                  gross(trades), gross(added), round(sum(extra)/len(extra),6) if extra else "-")
