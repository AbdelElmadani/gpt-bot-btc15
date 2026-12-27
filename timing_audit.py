"""One-shot timing audit. Reads local files only. All durations in seconds."""
import argparse
from collections import Counter
import gzip
import json
import math
import sqlite3
import time

from recorder import OUT, READER, read
from study import adapter


def stats(values):
    if not values:
        return "n/a"
    s = sorted(values)
    return "/".join(str(round(s[round((len(s)-1)*q)],3)) for q in (0,.5,.95,1))


def quote_gaps(rec):
    start, end = rec["opened"], rec["closed"]
    times = [start]+[row[0] for row in rec["quotes"]]+[end]
    holes = []
    for a,b in zip(times,times[1:]):
        if b-a <= 1.5 and b >= a:
            continue
        where = ("ORDER" if b<a else "ENTRY" if b> end-450 and a<end-10 else
                 "BEFORE" if b<=end-450 else "LAST10")
        holes.append((where,round(a-start,2),round(b-start,2)))
    return holes


def archived(folder):
    files = sorted(folder.glob("[0-9]*.json.gz"))[-8:]
    print("Archive | observed quote gaps >1.5s | offsets from open", flush=True)
    for path in files:
        with gzip.open(path) as f:
            d = json.load(f)
        if "quotes" not in d:
            print(path.name,d["issues"])
            continue
        holes = quote_gaps(d)
        e = d.get("events",{}).get("v1",{})
        print(d["ticker"],"gaps",dict(Counter(h[0] for h in holes)),
              "longest",sorted(holes,key=lambda h:h[1]-h[2])[:3],
              "last_miss_offset",round(e["last_miss"]-d["opened"],2) if "last_miss" in e else "-",
              "review_offset",round(e["at"]-d["opened"],2) if "at" in e else "-",
              "result",d.get("result"),flush=True)


def compare(feed,seconds):
    counts = Counter()
    ages, first, spacing, alt, latency = [],[],[],[],[]
    prev = None
    begin = time.monotonic()
    while time.monotonic()-begin<seconds:
        t = time.time()
        age = None
        try:
            ts, price = feed.prices(t,4)[-1]
            latency.append(time.time()-t)
            age = t-ts
            ages.append(age)
            counts["raw_ok" if 0<=age<=1.5 else "raw_age_fail"] += 1
            if ts!=prev:
                if prev is not None:
                    first.append(age)
                    spacing.append(ts-prev)
                prev = ts
        except (ValueError,IndexError,sqlite3.Error,OSError,TypeError) as exc:
            counts["raw_"+type(exc).__name__] += 1
        try:
            rows = read(feed.SIGNALS, """SELECT published,brti_age_ms,brti_price,signal
                FROM signals WHERE published<=? ORDER BY published DESC LIMIT 1""",(t,))
            if rows:
                pub,ms,p,label = rows[0]
                if ms is not None and math.isfinite(ms) and p and math.isfinite(p) and p>0:
                    source_age = t-pub+ms/1000
                    alt.append(source_age)
                    if (0<=t-pub<=.35 and 0<=source_age<=1.5
                            and label in ("NEUTRAL","UP_WARNING","DOWN_WARNING")):
                        counts["s5_brti_recent"] += 1
                        if age is not None and age>1.5:
                            counts["recent_s5_when_raw_old"] += 1
        except (sqlite3.Error,TypeError,OSError) as exc:
            counts["signals_"+type(exc).__name__] += 1
        time.sleep(.1)
    print(dict(counts))
    print("Seconds min/median/p95/max")
    for k,values in (("raw_age",ages),("raw_first_seen_age",first),
                     ("raw_timestamp_step",spacing),("raw_read_duration",latency),
                     ("s5_brti_source_age",alt)):
        print(k,stats(values))
    print("First seen includes polling delay. Separate reads are approximate. No source changes.")


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds",type=int,default=45,choices=range(1,121),metavar="1..120")
    args = parser.parse_args()
    archived(OUT)
    compare(adapter(READER),args.seconds)
