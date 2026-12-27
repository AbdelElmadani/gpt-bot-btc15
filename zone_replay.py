"""Read-only fixed-entry sensitivity. Compare identical tickers across parameters."""
from collections import Counter, defaultdict
from math import isfinite
from pathlib import Path
import sys

from replay import read
from zone import VARIANTS, inspect_zone, window


def extract(t):
    h = t["health"]
    k, left = t["market_ticker"], float(t["entry_seconds"])
    if not 10 < left <= 450:
        return "time"
    target = float(t["target_price"])
    if not (t["stake"] == 100 and t["result"] in ("WIN", "LOSS")
            and t["decision_price_source"] == "KALSHI_CF_BRTI"
            and h["snapshotBasis"] == "PRE_ENTRY" and h["preEntryComparable"] is True
            and h["capturedAtIso"] == t["entry_timestamp"]
            and h["marketTicker"] == k and h["targetPrice"] == target):
        return "metadata"
    # Health offsets start 900 s before entry. Open is at offset seconds-left.
    rows = [(s, p) for s, p in h["rawSamples"] if 0 <= s < 900]
    z = inspect_zone(rows, target, left, 900, left)
    flags = z["flags"]
    if any(v is None for v in flags.values()):
        return "coverage"
    entry = float(t["entry_btc_price"])
    if not isfinite(entry) or entry <= 0:
        return "metadata"
    current = abs(round(entry*100)-round(target*100))/100
    if current <= 22:
        flags = dict.fromkeys(VARIANTS, True)
    for duration in (360, 420, 480):
        stats = z["full"] if duration == 420 else window(rows, target, left, 900, duration)
        if stats is None:
            return "coverage"
        for width in (20, 21, 22, 23, 25):
            flags[f"{width}/{duration}"] = min(current, stats["nearest"]) <= width
    profile = (t.get("entry_diagnostics") or {}).get("entryProfile") or "OTHER"
    return profile, round(t["pnl"]*100), flags, t["entry_timestamp"]


def collect(paths):
    seen, conflicts, skipped = {}, set(), Counter()
    for path in paths:
        for t in read(path, scan_prices=False):
            if not isinstance(t, dict):
                skipped["invalid"] += 1
                continue
            if not (t.get("health") or {}).get("rawSamples"):
                skipped["no_tape"] += 1
                continue
            try:
                row = extract(t)
            except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                skipped["invalid"] += 1
                continue
            if isinstance(row, str):
                skipped[row] += 1
                continue
            k = t["market_ticker"]
            if k in seen:
                if seen[k] != row:
                    conflicts.add(k)
                else:
                    skipped["duplicates"] += 1
            seen[k] = row
    groups = defaultdict(list)
    for key in sorted(seen.keys()-conflicts):
        profile, pnl, flags, _ = seen[key]
        groups[profile].append((key, pnl, flags))
    print("Excluded rows", dict(skipped), "conflicting markets", len(conflicts))
    return groups


def summarize(group, rows):
    print(group, "N", len(rows), "negative", sum(p<0 for _,p,_ in rows))
    print("plan kept_W kept_L blocked_L gross_USD delta_orange newly_allowed_L")
    for name in rows[0][2]:
        kept = [p for _,p,f in rows if not f[name]]
        print(name, sum(p>0 for p in kept), sum(p<0 for p in kept),
              sum(p<0 and f[name] for _,p,f in rows), sum(kept)/100,
              sum(p*(int(f["orange"])-int(f[name])) for _,p,f in rows)/100,
              sum(p<0 and f["orange"] and not f[name] for _,p,f in rows))
    for k,p,f in rows:
        if p<0 or (f["orange"] and not f["route_pair"]):
            print(k, p/100, "blocked_by", *[n for n in VARIANTS if f[n]])


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("Pass paper SQLite, daily JSON or loss JSON files")
    for group, rows in collect(map(Path, sys.argv[1:])).items():
        summarize(group, rows)
