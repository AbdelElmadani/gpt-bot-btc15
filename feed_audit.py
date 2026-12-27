"""Read-only diagnosis of pre-signal failures. No HTTP, writes or service changes."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import time

from recorder import READER, read
from study import DB, adapter


def gaps(rows, start, end):
    # An event timestamp is not proof that its row was visible at the time.
    anchors = [t for t, in rows if start-4 <= t <= end]
    spans = []
    prev = None
    for t in anchors+[end]:
        a = start if prev is None else max(start,prev+1.5)
        if t > a:
            spans.append((a,t))
        prev = t
    return spans


def history(feed):
    rows = read(DB, "SELECT ticker,closes,events FROM markets ORDER BY rowid DESC LIMIT 12")
    for k, close, payload in rows:
        events = json.loads(payload)
        e = events.get("v1",{})
        print(k,"v1",e.get("stop") or e.get("plans",{}).get("route_calm_both","OPEN"),
              "misses", e.get("misses",0), "last", e.get("issue"),
              "profiles_stopped",sum(x.get("stop")=="UNKNOWN_FEED" for x in events.values()))
        if not e.get("misses"):
            continue
        start, end = close-450,min(time.time(),close-15,e.get("start",close))
        if end <= start:
            continue
        price_rows = read(feed.CALM, "SELECT ts FROM raw_prices WHERE ts BETWEEN ? AND ? ORDER BY ts",
                          (start-4,end))
        if not price_rows:
            print("  historical BRTI unavailable")
            continue
        spans = gaps(price_rows,start,end)
        print("  BRTI rows",len(price_rows),"possible stale intervals",len(spans),
              "seconds", round(sum(b-a for a,b in spans),3),
              "longest", round(max((b-a for a,b in spans),default=0),3))
    print("Possible gaps only. Old failures have no timestamp or source.",flush=True)


def probe(feed,path):
    stage = "market"
    try:
        m = feed.market(time.time())
        if not m:
            return "no_market"
        stage = "quote"
        feed.quote(path,m)
        stage = "BRTI"
        at = time.time()
        ts, price = feed.prices(at,4)[-1]
        if not 0 <= at-ts <= 1.5:
            return "BRTI_age_over_1.5s"
        return "OK"
    except Exception as exc:
        return stage+"_"+type(exc).__name__


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds",type=int,default=60,choices=range(1,301),metavar="1..300")
    args = parser.parse_args()
    feed = adapter(READER)
    path = Path("/run/user")/str(os.getuid())/"btc15-kalshi-quotes/quote.json"
    history(feed)
    counts = Counter()
    longest = streak = 0
    until = time.monotonic()+args.seconds
    while time.monotonic()<until:
        state = probe(feed,path)
        counts[state] += 1
        streak = 0 if state=="OK" else streak+1
        longest = max(streak,longest)
        time.sleep(.25)
    print("Current sample only",dict(counts),"longest consecutive misses",longest)


if __name__ == "__main__":
    main()
