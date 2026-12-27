"""Read-only historical coverage and capacity checks. No order simulation across time."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sqlite3
import sys

from depth import measure, CAPS


def daily(paths):
    records = {}
    conflicts = set()
    for path in paths:
        with path.open() as stream:
            for item in json.load(stream)["data"].get("protectionDecisions", []):
                if item["key"].startswith("paper_prevent5:"):
                    key = item["ticker"]
                    if records.setdefault(key, item["record"]) != item["record"]:
                        conflicts.add(key)
    reviews = [v for k,v in records.items() if k not in conflicts]
    skipped = [v for v in reviews if v.get("status") == "SKIP_NO_DEPTH"]
    print("Reviews", len(reviews), "conflicts excluded", len(conflicts),
          "SKIP_NO_DEPTH", len(skipped))
    print("Initial direction only", Counter(r.get("holdOutcome") for r in skipped),
          Counter(r.get("originalRoute") for r in skipped))
    known = [r["holdPnl"] for r in skipped if r.get("holdPnl") is not None]
    print("Original ask hypothetical gross", round(sum(known), 2), "known", len(known),
          "recheckAsk present", sum(r.get("recheckAsk") is not None for r in skipped))


def audit(db):
    groups = defaultdict(Counter)
    for exp, ver, payload, result in db.execute(
            "SELECT experiment,version,event,result FROM study WHERE state='DONE'"):
        counts = groups[exp,ver]
        counts["total"] += 1
        try:
            event = json.loads(payload)
            if not isinstance(event, dict):
                raise ValueError
            if event.get("failure") != "SKIP_NO_DEPTH":
                continue
            counts["skipped"] += 1
            if "book" not in event:
                counts["missing"] += 1
                continue
            side = event["initial"]["side"]
            book = measure(event["book"], side)
        except (KeyError, ValueError, TypeError):
            counts["invalid"] += 1
            continue
        counts[book["reason"]] += 1
        if book["reason"] == "THIN":
            outcome = "unknown" if result not in ("yes","no") else (
                "W" if (side == "UP") == (result == "yes") else "L")
            for name in CAPS:
                if book["cases"][name]["full"]:
                    counts[name+"_"+outcome] += 1
    return groups


if __name__ == "__main__":
    paths = [Path(x).expanduser().resolve() for x in sys.argv[1:]]
    if paths and all(p.suffix == ".json" for p in paths):
        daily(paths)
    elif len(paths) == 1:
        db = sqlite3.connect(paths[0].as_uri()+"?mode=ro", uri=True)
        try:
            print("Clean SKIP_NO_DEPTH capacity only. Cumulative caps, initial direction, no other gates or fills.")
            for key, counts in audit(db).items():
                print(*key, dict(counts))
        finally:
            db.close()
    else:
        sys.exit("Pass one Clean study.sqlite3 or one or more daily JSON paths")
