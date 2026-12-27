"""Audit recorded Clean paper decisions. Never reconstruct a missing Calm color."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from calm import compare, controls
from study import pnl
from zone import inspect_zone


def read_only(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=1)


def classify(event, history=None):
    at = event["checked"]
    left = event["close"]-at
    if not 10 < left <= 450:
        return "outside_time"
    if not (.5 <= event["ask"] < 1 and event["initial"]["side"] in ("UP","DOWN")):
        return "invalid_entry"
    start = max(event["opened"]+90, at-420)
    rows = [(t,p) for t,p in event["prices"] if start <= t <= at]
    if not rows:
        return "missing_tape"
    origin = "recorded"
    if rows[0][0]-start > 1.5 and history is not None:
        older = history.execute(
            "SELECT ts,price FROM raw_prices WHERE ts>=? AND ts<? ORDER BY ts LIMIT 500",
            (start,rows[0][0])).fetchall()
        rows = older + rows
        origin = "backfilled"
    z = inspect_zone(rows, event["target"], event["opened"], at, left)
    hit = z["flags"]["route_pair"]
    if hit is None:
        return "missing_coverage"
    return origin, hit


def audit(db, history=None):
    groups = defaultdict(list)
    counts = defaultdict(Counter)
    seen = set()
    for k, run, version, raw, outcome in db.execute(
            "SELECT ticker,experiment,version,event,result FROM study WHERE state='DONE' ORDER BY close"):
        cohort = (run, version)
        tally = counts[cohort]
        if k in seen:
            raise ValueError("Duplicate market")
        seen.add(k)
        try:
            e = json.loads(raw)
            if e["plans"].get("no_orange") != "PAPER_BUY":
                tally["not_control_buy"] += 1
                continue
            if e["ticker"] != k:
                raise ValueError("ticker mismatch")
            state = classify(e, history)
            if isinstance(state, str):
                tally[state] += 1
                continue
            origin, blocked = state
            if blocked:
                tally["already_blocked_"+origin] += 1
                continue
            tally["route_pair_"+origin] += 1
            e["first"] = e["initial"]
            e["plans"] = dict(route_pair="PAPER_BUY", **controls("PAPER_BUY", e.get("calm")))
            groups[cohort, origin].append((k, {"recorded":e}, outcome))
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            tally["invalid"] += 1
    for cohort, counts_for_run in counts.items():
        print(cohort, dict(counts_for_run))
    for (cohort, origin), rows in groups.items():
        print(cohort, origin, "fixed entry, no replacement buys")
        compare(rows, ("recorded",), pnl)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("study", type=Path)
    parser.add_argument("--history", type=Path)
    args = parser.parse_args()
    with closing(read_only(args.study)) as db:
        if args.history:
            with closing(read_only(args.history)) as history:
                audit(db, history)
        else:
            audit(db)
