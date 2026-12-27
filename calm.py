"""Paired Market Calm V4 comparisons after the same route_pair decision."""
from collections import Counter
from math import isfinite
import json
import sqlite3

VERSION = "market-calm-15m-v4"
EXTRA = ("route_calm_final", "route_calm_both")
MODES = ("route_pair", *EXTRA)


def snapshot(feed, market, at):
    """Capture status and its explanation together. Never search past a bad latest row."""
    unknown = {"status": "UNKNOWN"}
    try:
        if not hasattr(feed, "CALM") or not hasattr(feed, "read"):
            status = feed.calm(market, at)
            return {"status": status} if status in ("RED", "GREEN") else unknown
        sql = ("SELECT published,ticker,target,status,detail FROM decisions "
               "WHERE version=? AND published<=? ORDER BY published DESC LIMIT 1")
        try:
            rows = feed.read(feed.CALM, sql, (VERSION, at))
        except sqlite3.OperationalError as exc:
            if str(exc) != "no such column: detail":
                raise
            # Some readers only store the core V4 fields. Keep the same cutoff.
            rows = feed.read(feed.CALM, sql.replace(",detail ", ",NULL "), (VERSION, at))
        if not rows:
            return dict(unknown, reason="missing")
        ts, ticker, target, status, detail = rows[0]
        if not 0 <= at-ts <= 3:
            return dict(unknown, reason="stale")
        if ticker != market["ticker"] or not abs(target-market["target"]) <= .011:
            return dict(unknown, reason="mismatch")
        if status not in ("RED", "GREEN"):
            return dict(unknown, reason="monitor")
        result = dict(status=status, published=ts, age=round(at-ts, 4))
        try:
            meta = json.loads(detail)
            for key in ("crossings", "approaches", "reversals", "efficiency"):
                value = meta.get(key)
                if isinstance(value, (float, int)) and isfinite(value):
                    result[key] = value
            flags = meta.get("flags")
            if isinstance(flags, list):
                result["flags"] = [s[:64] for s in flags[:5] if isinstance(s, str)]
            result["recovered"] = meta.get("recoveryApplied") is True
        except (ValueError, TypeError, AttributeError, OverflowError):
            result["missing_detail"] = True
        return result
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError):
        return dict(unknown, reason="read_error")


def controls(base, states):
    if base != "PAPER_BUY":
        return dict.fromkeys(EXTRA, base)
    if not isinstance(states, (list, tuple)) or len(states) != 2:
        return dict.fromkeys(EXTRA, "UNKNOWN_CALM")
    def check(seq):
        if any(s not in ("GREEN", "RED") for s in seq):
            return "UNKNOWN_CALM"
        return "CALM" if "RED" in seq else "PAPER_BUY"
    return dict(zip(EXTRA, (check(states[-1:]), check(states))))


def compare(rows, profiles, pnl):
    """Condition on actual route_pair paper buys and require both observations."""
    print("Calm after route_pair | complete pairs only | gross paper USD")
    for name in profiles:
        counts = Counter()
        pairs = []
        for _, events, outcome in rows:
            e = events.get(name, {})
            plans = e.get("plans", {})
            if plans.get("route_pair") != "PAPER_BUY":
                continue
            if e.get("misses") or not all(plans.get(k) in ("CALM", "PAPER_BUY") for k in EXTRA):
                counts["unknown"] += 1
                continue
            if outcome not in ("yes", "no"):
                counts["pending"] += 1
                continue
            value = pnl(e, outcome)
            pairs.append([value if plans[k] == "PAPER_BUY" else 0 for k in MODES])
            counts["/".join(e["calm"])+(" W" if value>0 else " L")] += 1
        print(name, "eligible_settled", len(pairs), dict(counts))
        print("mode kept_W kept_L missed_W blocked_L missed_USD saved_USD gross_USD delta")
        for i, mode in enumerate(MODES):
            missing = [p[0] for p in pairs if p[i] == 0]
            print(mode, sum(p[i]>0 for p in pairs), sum(p[i]<0 for p in pairs),
                  sum(v>0 for v in missing), sum(v<0 for v in missing),
                  round(sum(v for v in missing if v>0),2),
                  round(-sum(v for v in missing if v<0),2),
                  round(sum(p[i] for p in pairs),2), round(-sum(missing),2))
