"""Read one sample day offline. No network, database writes or service changes."""
import gzip
import json
import math
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path

from score import evaluate


def good(x):
    return type(x) in (int, float) and math.isfinite(x)


def tick(row):
    pub, label, _, _, _, ms, _, price, _ = row
    if (label in ("NEUTRAL","UP_WARNING","DOWN_WARNING") and good(ms)
            and 0 <= ms <= 1000 and good(price) and price > 0):
        return pub-ms/1000, price


def gaps(d, name, limit):
    end = d["closed"]
    times = [d["opened"]] + [r[0] for r in d[name]] + [end]
    return {("ORDER" if b<a else "BEFORE" if b<=end-450 else
             "LAST10" if a>=end-10 else "ENTRY")
            for a,b in zip(times,times[1:]) if b-a>limit or b<a}


def compare(d, totals, values):
    rows = d["signals"]
    pubs = [r[0] for r in rows]
    if any(not good(t) for t in pubs) or pubs != sorted(pubs):
        raise ValueError("signal order")
    # Offline alignment only. Use the earliest publication for each estimated tick.
    ticks = {}
    for row in rows:
        item = tick(row)
        if item:
            ticks.setdefault(round(item[0], 3), item[1])
    times = sorted(ticks)
    target = d["target"]
    for t, price in d["prices"]:
        totals["raw"] += 1
        if not good(price) or price<=0 or not times:
            continue
        i = bisect_right(times,t)
        near = min(times[max(i-1,0):i+1], key=lambda s:abs(s-t))
        if abs(near-t) > .050001:
            continue
        alt = ticks[near]
        values["aligned_abs_USD"].append(abs(price-alt))
        values["aligned_offset_ms"].append(abs(near-t)*1000)
        totals["same_cent"] += round(price*100)==round(alt*100)
        totals["zone22_disagree"] += ((abs(round(price*100)-round(target*100))<=2200)
                                      != (abs(round(alt*100)-round(target*100))<=2200))
    # At recorded decisions never use later publications or fall back past a bad row.
    e = d.get("events",{}).get("v1",{})
    for stage, key, age_key in (("start","first","initial_price_age"),("at","final","price_age")):
        t, sample = e.get(stage), e.get(key)
        if not good(t) or not sample:
            continue
        totals[stage+"_seen"] += 1
        i = bisect_right(pubs,t)-1
        item = tick(rows[i]) if i>=0 else None
        if not item or t-pubs[i]>.35 or not 0<=t-item[0]<=1.5:
            totals[stage+"_no_valid_s5_price"] += 1
            continue
        alt = evaluate("v1", item[1], target, d["closed"]-t)
        if alt is None:
            totals[stage+"_late"] += 1
            continue
        values[stage+"_abs_USD"].append(abs(sample["price"]-item[1]))
        totals[stage+"_side_changed"] += sample["side"] != alt["side"]
        totals[stage+"_eligibility_changed"] += sample["eligible"] != alt["eligible"]
        if good(e.get(age_key)) and e[age_key]>1.5:
            totals[stage+"_raw_old_s5_recent"] += 1
            if stage=="at":
                print(d["ticker"],"old final",round(e[age_key],3),"S5 age",
                      round(t-item[0],3),"score",round(sample["score"],3),
                      "->",round(alt["score"],3),alt["side"],"eligible",alt["eligible"])


def main(folder):
    groups = defaultdict(Counter)
    values = defaultdict(list)
    coverage = Counter()
    for path in sorted(folder.glob("[0-9]*.json.gz")):
        try:
            with gzip.open(path) as f:
                d = json.load(f)
            if "ticker" not in d:
                coverage["missing_market"] += 1
                continue
            local, stats = Counter(), defaultdict(list)
            for name, limit in (("quotes",1.5),("calm",3)):
                flags = gaps(d,name,limit)
                local.update(name+"_"+flag for flag in flags)
                if not flags:
                    local[name+"_clear"] += 1
            compare(d,local,stats)
            version = d.get("version") or "unversioned"
            local["markets"] += 1
            groups[version].update(local)
            for k,v in stats.items():
                values[version,k].extend(v)
        except (OSError,EOFError,ValueError,TypeError,KeyError,IndexError) as exc:
            print(path.name,type(exc).__name__)
            coverage["unreadable"] += 1
    print("Excluded",dict(coverage),"Gap counts are markets, labels may overlap.")
    for version, counts in groups.items():
        print(version,dict(counts))
        for key in ("aligned_abs_USD","aligned_offset_ms","start_abs_USD","at_abs_USD"):
            xs=sorted(values[version,key])
            print(key,"N",len(xs),"median/p95/max",
                  [round(xs[round(q*(len(xs)-1))],4) for q in (.5,.95,1)] if xs else "-")
    print("Alignment +/-50ms is diagnostic only. Publication does not prove visibility.")
    print("Score comparisons exclude other gates. No simulated orders.")


if __name__=="__main__":
    main(Path.home()/".gpt-btc15-paper"/"sample-v1")
