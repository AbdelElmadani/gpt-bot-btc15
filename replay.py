"""Fixed-entry sensitivity and separate price-only scans of individual loss tapes."""
import csv
import io
import json
import sqlite3
import sys
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from score import evaluate, PROFILES


def read(path, scan_prices=True):
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z, z.open("trades.csv") as f:
            yield from csv.DictReader(io.TextIOWrapper(f))
    elif path.suffix == ".json":
        data = json.loads(path.read_text())["data"]
        if "lossTrade" in data:
            if scan_prices:
                scan(data)
            yield data["lossTrade"]
        yield from data["paperTrades"]
    elif path.suffix == ".csv":
        with path.open() as f:
            yield from csv.DictReader(f)
    else:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
            for (value,) in db.execute("SELECT data_json FROM trades"):
                yield json.loads(value)


def scan(data):
    t = data["lossTrade"]
    start = datetime.fromisoformat(t["entry_timestamp"].replace("Z", "+00:00")).timestamp()
    close = round(start+float(t["entry_seconds"]))
    print("Price only from original entry, seconds left after recheck", t["market_ticker"])
    for name in ("v1", "smooth", "normal6"):
        pending = None
        outcome = "NO_SIGNAL"
        for at, price in data["btc15HealthTape"]:
            if at < start:
                continue
            left = close-at
            c = evaluate(name, price, t["target_price"], left)
            if not c:
                continue
            if pending is None:
                if left > 15 and c["eligible"]:
                    pending = at, c["side"]
                    outcome = "INCOMPLETE"
            elif at-pending[0] >= 5:
                if at-pending[0] <= 6.25:
                    outcome = (f"{left:.2f}s {c['side']}" if c["eligible"] and c["side"]==pending[1]
                               else "FAILED_RECHECK")
                break
        print(name, outcome)


def main(paths):
    rows = {}
    conflicts = set()
    for path in paths:
        for t in read(path):
            profile = t.get("profile") or (t.get("entry_diagnostics") or {}).get("entryProfile")
            if profile != "TIME_SCORE_V1" or t.get("result") not in ("WIN", "LOSS"):
                continue
            if float(t["stake"]) != 100:
                continue
            key = t["market_ticker"]
            row = tuple(float(t[k]) for k in ("entry_btc_price", "target_price", "entry_seconds", "pnl"))
            if key in rows and rows[key] != row:
                conflicts.add(key)
            rows[key] = row
    for k in conflicts:
        del rows[k]
    print("Recorded trades", len(rows), "conflicts removed", len(conflicts))
    print("Fixed entries only, final time >10s. No replacement trades or new opportunities.")
    print("profile kept_W kept_L gross_USD")
    for name in PROFILES:
        kept = []
        for price, target, left, net in rows.values():
            c = evaluate(name, price, target, left)
            if c and c["eligible"]:
                kept.append(net)
        print(name, sum(v>0 for v in kept), sum(v<0 for v in kept), round(sum(kept), 2))


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("Pass daily JSON, loss JSON, CSV, trades.zip or paper SQLite")
    main(map(Path, sys.argv[1:]))
