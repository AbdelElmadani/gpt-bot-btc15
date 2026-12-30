"""Independent paper clocks, one five-second review per profile and market."""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import sqlite3
import time
from collections import Counter
from pathlib import Path

import v5
import v6
from depth import measure, depth_report, needs_result
from calm import EXTRA, compare, snapshot
from zone import VARIANTS, inspect_zone
from score import PROFILES, evaluate
from gates import PLANS, STAKE, decisions, orange, s5, inspect_s5

SCAN_MAX_AGE = 3.0
REVIEW_MAX_AGE = 1.5

ROOT = Path.home()/".gpt-btc15-paper"
DB = ROOT/"runs.sqlite3"


def adapter(path):
    # Explicit local price/quote reader supplied by the operator.
    spec = importlib.util.spec_from_file_location("market_reader", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def version(reader):
    files = [Path(__file__).with_name(n) for n in ("study.py", "gates.py", "score.py", "zone.py", "calm.py", "depth.py", "v5.py", "v6.py")]
    return hashlib.sha256(b"".join(p.read_bytes() for p in files+[reader])).hexdigest()[:12]


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS markets(
        ticker TEXT PRIMARY KEY, version TEXT, closes REAL, events TEXT,
        result TEXT, retry REAL DEFAULT 0)""")


def save(db, ticker, events):
    with db:
        db.execute("UPDATE markets SET events=? WHERE ticker=?",
                   (json.dumps(events, allow_nan=False), ticker))


def end(event, reason=None):
    if reason:
        event["stop"] = reason
    event["plans"] = decisions(event)


def interrupt(events):
    for event in events.values():
        if "plans" not in event:
            end(event, "INTERRUPTED")


def review(feed, path, market, due, events, clock):
    requested = clock()
    book = feed.get(market["ticker"], book=True)
    received = clock()
    quote = feed.quote(path, market)
    at = clock()
    left = market["close"]-at
    rows = feed.prices(at, 422)
    zone = inspect_zone(rows, market["target"], market["opened"], at, left)
    nearest = zone["full"]["nearest"] if zone["full"] else None
    reading = snapshot(feed, market, at)
    signals = feed.signals(min(events[n]["start"] for n in due), at)
    for name in due:
        event = events[name]
        start = event["start"]
        side = event["first"]["side"]
        final = evaluate(name, rows[-1][1], market["target"], left)
        try:
            stats = measure(book, side)
        except ValueError:
            end(event, "UNKNOWN_BOOK")
            continue
        ask, depth = stats["ask"], stats["size"]
        event.update(book_study=stats, book_request=requested, book_received=received,
                     book_latency=received-requested)
        event.update(at=at, final=final, zone=zone, nearest=nearest, ask=ask, depth=depth,
                     price_age=at-rows[-1][0], calm=[event["initial_calm"], reading["status"]], final_v4=reading)
        if not final:
            end(event, "LATE")
        elif not 0 <= event["price_age"] <= REVIEW_MAX_AGE or quote["received"] < start:
            end(event, "UNKNOWN_DATA")
        elif not final["eligible"] or final["side"] != side:
            end(event, "RECHECK")
        elif stats["reason"] == "EMPTY":
            end(event, "EMPTY_BOOK")
        elif stats["reason"] == "ASK_GUARD":
            end(event, "ASK_GUARD")
        else:
            event["s5_detail"] = inspect_s5(
                [s for s in signals if start <= s[0] <= at], start, at, side)
            event["s5"] = event["s5_detail"]["status"]
            # Keep the wait, exact book, zone, recheck and both Calm readings fixed.
            if stats["reason"] == "FULL" and event["s5"] != "UNKNOWN_S5":
                event["without_warning"] = decisions(dict(event, s5="PASS"))["route_calm_both"]
            # Evaluate all non-depth checks on the same snapshot even for thin books.
            gate = decisions(event)["route_calm_both"]
            event["depth_control"] = "PASS" if gate == "PAPER_BUY" else gate
            end(event, "DEPTH" if stats["reason"] == "THIN" else None)
    done = clock()
    for name in due:
        event = events[name]
        if (not event["start"]+5 <= requested <= received <= at <= done
                or done-received > .35 or done-event["start"] > 6.25
                or market["close"]-done <= 10):
            end(event, "LATE")
    if "v1" in due:
        e = events["v1"]
        try:
            shadow = v5.decision(e, market, rows, signals)
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            shadow = "UNKNOWN_V5_" + type(exc).__name__
        e["plans"][v5.PLAN] = shadow
        v6.record(feed, e, market, rows, signals, quote, clock, REVIEW_MAX_AGE)


def tick(db, feed, path, market, started, run, clock=time.time):
    key = market["ticker"]
    row = db.execute("SELECT events,version FROM markets WHERE ticker=?", (key,)).fetchone()
    if not row:
        events = {name: {} for name in PROFILES}
        if started > market["opened"]:
            for event in events.values():
                end(event, "STARTUP")
        with db:
            db.execute("INSERT INTO markets(ticker,version,closes,events) VALUES(?,?,?,?)",
                       (key, run, market["close"], json.dumps(events)))
    else:
        events = json.loads(row[0])
        if row[1] != run:
            return
    active = [n for n in events if "plans" not in events[n]]
    now = clock()
    if not active or market["close"]-now > 450:
        return
    due = [n for n in active if "start" in events[n] and now-events[n]["start"] >= 5]
    if due:
        try:
            review(feed, path, market, due, events, clock)
        except Exception as exc:
            for n in due:
                end(events[n], "UNKNOWN_"+type(exc).__name__)
        save(db, key, events)
    waiting = [n for n in active if "start" not in events[n] and "plans" not in events[n]]
    if not waiting:
        return
    now = clock()
    if market["close"]-now <= 15:
        for n in waiting:
            end(events[n], "UNKNOWN_GAPS" if events[n].get("misses") else "NO_SIGNAL")
        save(db, key, events)
        return
    stage = "QUOTE"
    try:
        q = feed.quote(path, market)
        asks = {side:q[key] for side,key in (("UP","yes_ask"),("DOWN","no_ask"))}
        if any(not 0 < ask <= 1 for ask in asks.values()):
            raise ValueError("ask")
        at = clock()
        stage = "BRTI"
        ts, price = feed.prices(at, 4)[-1]
        stage = "BRTI_AGE"
        if not 0 <= at-ts <= SCAN_MAX_AGE:
            raise ValueError("stale price")
        stage = "SCORE"
        candidates = {n: evaluate(n, price, market["target"], market["close"]-at)
                      for n in waiting}
    except Exception as exc:
        issue = stage+"_"+type(exc).__name__
        print("feed miss",key,now,issue,flush=True)
        for name in waiting:
            event = events[name]
            if not event.get("consecutive"):
                event["failed_poll_runs"] = event.get("failed_poll_runs", 0)+1
            event["misses"] = event.get("misses", 0)+1
            event["consecutive"] = event.get("consecutive", 0)+1
            event.update(issue=issue, last_miss=now)
            history = event.setdefault("issue_counts", {})
            history[issue] = history.get(issue,0)+1
            if event["consecutive"] >= 4:
                end(event, "UNKNOWN_FEED")
        save(db, key, events)
        return
    changed = False
    for name in waiting:
        if events[name].get("consecutive"):
            events[name].update(consecutive=0, recovered_at=at)
            changed = True
    ready = [n for n, c in candidates.items() if c and c["eligible"]]
    if ready:
        reading = snapshot(feed, market, at)
        for name in ready:
            c = candidates[name]
            ask = asks[c["side"]]
            events[name].update(start=at, initial_price_age=at-ts, first=c, initial_calm=reading["status"], initial_v4=reading, initial_ask=ask)
            if c["seconds"] <= 15 or not .5 <= ask < 1:
                end(events[name], "INITIAL_GUARD")
    if ready or changed:
        save(db, key, events)


def paired_s5(e):
    return (not e.get("stop") and not e.get("misses")
            and e.get("without_warning") == "PAPER_BUY"
            and e.get("s5") in ("PASS", "WARNING"))


def s5_report(rows):
    print("S5 | same 5s wait, top depth, route_pair and both Calm checks | gross USD")
    for name in PROFILES:
        counts = Counter()
        kept = []
        blocked = []
        for _, events, outcome in rows:
            e = events.get(name, {})
            if not paired_s5(e):
                counts[e.get("stop") or ("GAPS" if e.get("misses") else
                       e.get("without_warning", e.get("s5", "NO_REVIEW")))] += 1
            elif outcome not in ("yes", "no"):
                counts["pending"] += 1
            elif e["s5"] == "WARNING":
                blocked.append(pnl(e,outcome))
            else:
                kept.append(pnl(e,outcome))
        print(name, "excluded", dict(counts), "pass", len(kept),
              "pass_losses", sum(x < 0 for x in kept),
              "saved_L", sum(x < 0 for x in blocked),
              "missed_W", sum(x > 0 for x in blocked),
              "with", round(sum(kept),2), "without", round(sum(kept+blocked),2),
              "warning_delta", round(-sum(blocked),2))


def settle(db, feed, now):
    row = db.execute("""SELECT ticker,events FROM markets
        WHERE result IS NULL AND closes<=? AND retry<=? ORDER BY retry,closes LIMIT 1""",
                     (now-3, now)).fetchone()
    if not row:
        return
    key, payload = row
    events = json.loads(payload)
    interrupt(events)
    save(db, key, events)
    with db:
        db.execute("UPDATE markets SET retry=? WHERE ticker=?", (now+90, key))
    pending = any("PAPER_BUY" in e["plans"].values() or needs_result(e) or paired_s5(e)
                  for e in events.values())
    outcome = feed.result(key) if pending else "unused"
    if outcome in ("yes", "no") or not pending:
        with db:
            db.execute("UPDATE markets SET result=? WHERE ticker=?", (outcome, key))
        print(key, outcome, flush=True)


def run_bot(feed, path, run):
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with (ROOT/"paper.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db = sqlite3.connect(DB)
        init(db)
        started = time.time()
        for key, payload in db.execute("SELECT ticker,events FROM markets WHERE result IS NULL").fetchall():
            events = json.loads(payload)
            interrupt(events)
            save(db, key, events)
        print("PAPER ONLY", run, flush=True)
        next_check = log_at = 0
        while True:
            now = time.time()
            try:
                market = feed.market(now)
                if market:
                    tick(db, feed, path, market, started, run)
                if now >= next_check:
                    next_check = now+10
                    if not market or market["close"]-now > 455:
                        settle(db, feed, now)
                if now >= log_at:
                    print("heartbeat", market["ticker"] if market else "NO_MARKET", flush=True)
                    log_at = now+60
            except (ValueError, OSError, KeyError, sqlite3.OperationalError) as exc:
                print("feed issue", type(exc).__name__, flush=True)
                time.sleep(2)
            time.sleep(.25)


def pnl(event, result):
    won = (event["first"]["side"] == "UP") == (result == "yes")
    return round(STAKE/event["ask"]-STAKE, 2) if won else -STAKE


def zone_report(rows):
    print("Orange comparison by score on common settled markets")
    print("profile paired variant wins losses gross_USD delta_orange extra_W extra_L")
    for profile in PROFILES:
        pairs = []
        for _, events, result in rows:
            e = events.get(profile, {})
            if e.get("misses"):
                continue
            reasons = [e.get("plans", {}).get(k, "OPEN") for k in VARIANTS]
            if any(r.startswith("UNKNOWN") or r in ("OPEN", "STARTUP", "INTERRUPTED", "LATE")
                   for r in reasons):
                continue
            if "PAPER_BUY" in reasons and result not in ("yes", "no"):
                continue
            pairs.append([pnl(e, result) if r == "PAPER_BUY" else 0 for r in reasons])
        for i, name in enumerate(VARIANTS):
            vals = [p[i] for p in pairs]
            print(profile, len(vals), name, sum(v>0 for v in vals), sum(v<0 for v in vals),
                  round(sum(vals), 2), round(sum(p[i]-p[0] for p in pairs), 2),
                  sum(p[i]>0 and not p[0] for p in pairs),
                  sum(p[i]<0 and not p[0] for p in pairs))


def report(db, detail=False):
    for (run,) in db.execute("SELECT DISTINCT version FROM markets"):
        rows = [(k, json.loads(p), r) for k, p, r in db.execute(
            "SELECT ticker,events,result FROM markets WHERE version=? ORDER BY closes", (run,))]
        print("PAPER", run, "markets", len(rows))
        v5.report(rows, pnl)
        v6.report(rows, pnl)
        # Independent of missing comparisons in other score profiles.
        counts = Counter()
        total = 0
        gaps = Counter()
        gap_total = 0
        for _, events, outcome in rows:
            e = events.get("v1", {})
            decision = e.get("plans", {}).get("route_calm_both", "OPEN_OR_UNAVAILABLE")
            if e.get("misses"):
                counts["GAPS"] += 1
                if decision != "PAPER_BUY":
                    gaps[decision] += 1
                elif outcome in ("yes","no"):
                    value = pnl(e,outcome)
                    gaps["LOSS" if value < 0 else "WIN"] += 1
                    gap_total += value
                else:
                    gaps["PENDING"] += 1
            elif decision != "PAPER_BUY":
                counts[decision] += 1
            elif outcome in ("yes","no"):
                won = (e["first"]["side"] == "UP") == (outcome == "yes")
                counts["WIN" if won else "LOSS"] += 1
                total += pnl(e, outcome)
            else:
                counts["PENDING"] += 1
        print("Five checks | v1 route_calm_both", dict(counts), "gross_USD", round(total,2))
        if gaps:
            print("GAPS separate v1 route_calm_both",dict(gaps),"gross_USD",round(gap_total,2))
        available = {plan for _, events, _ in rows for e in events.values()
                     for plan in e.get("plans", {})}
        if any("book_study" in e for _, events, _ in rows for e in events.values()):
            depth_report(rows, PROFILES)
        if any("s5_detail" in e for _, events, _ in rows for e in events.values()):
            s5_report(rows)
        if set(EXTRA) <= available:
            compare(rows, PROFILES, pnl)
        if set(VARIANTS) <= available:
            zone_report(rows)
        for plan in PLANS:
            if plan not in available:
                continue
            paired = []
            excluded = Counter()
            for key, events, result in rows:
                reasons = [e.get("plans", {}).get(plan, "OPEN") for e in events.values()]
                issue = next((r for r in reasons if r.startswith("UNKNOWN") or
                              r in ("OPEN", "STARTUP", "INTERRUPTED", "LATE")), None)
                if not issue and any(e.get("misses") for e in events.values()):
                    issue = "GAPS"
                if issue or (result not in ("yes","no") and "PAPER_BUY" in reasons):
                    excluded[issue or "PENDING"] += 1
                    continue
                if detail:
                    for name, e in events.items():
                        final = e.get("final") or {}
                        print(key, name, plan, e["plans"][plan], final.get("route"),
                              final.get("seconds"), final.get("score"), final.get("need"),
                              e.get("nearest"), e.get("ask"), result, e.get("calm"))
                        if plan == "route_pair" and e["plans"][plan] == "PAPER_BUY":
                            print("V4", e.get("initial_v4"), e.get("final_v4"))
                paired.append([pnl(events[n], result) if events[n]["plans"][plan]=="PAPER_BUY"
                               else 0 for n in PROFILES])
            print(plan, "paired", len(paired), "excluded", dict(excluded))
            print("profile wins losses gross_USD delta_v1 added_W added_L removed_W removed_L")
            for i, name in enumerate(PROFILES):
                values = [p[i] for p in paired]
                print(name, sum(v>0 for v in values), sum(v<0 for v in values),
                      round(sum(values), 2), round(sum(p[i]-p[0] for p in paired), 2),
                      *[sum(p[a]*sign>0 and p[b]==0 for p in paired)
                        for a,b in ((i,0),(0,i)) for sign in (1,-1)])


def doctor(feed, path, run):
    m = feed.market(time.time())
    if not m:
        raise SystemExit("No unique current market")
    feed.quote(path, m)
    at = time.time()
    prices = feed.prices(at, 422)
    if orange(prices, m["target"], m["opened"], at) is None:
        raise SystemExit("Price window incomplete or too early in market")
    reading = snapshot(feed, m, at)
    if reading["status"] not in ("GREEN", "RED"):
        raise SystemExit("Market Calm V4 unavailable: "+reading.get("reason","unknown"))
    signals = feed.signals(at-5, at)
    if s5(signals, at-5, at, "UP") == "UNKNOWN_S5":
        raise SystemExit("S5 incomplete")
    v6.preflight(feed, signals[-1])
    if not callable(getattr(feed, "result", None)):
        raise SystemExit("Missing settlement reader")
    book = feed.get(m["ticker"], book=True)
    sides = {side:measure(book, side)["reason"] for side in ("UP","DOWN")}
    if all(value == "EMPTY" for value in sides.values()):
        raise SystemExit("No book levels on either side")
    if time.time() >= m["close"]:
        raise SystemExit("Market changed during check")
    print("PAPER", run, m["ticker"], "V4", reading["status"], "S5 samples",
          len(signals), "book", sides, "reader check OK")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["doctor", "run", "report"])
    parser.add_argument("--detail", action="store_true")
    parser.add_argument("--reader", type=Path)
    args = parser.parse_args()
    if args.command == "report":
        if not DB.exists():
            raise SystemExit("No paper database yet")
        report(sqlite3.connect(DB.as_uri()+"?mode=ro", uri=True), args.detail)
    else:
        if not args.reader:
            parser.error("--reader path to trusted local sources.py required")
        feed = adapter(args.reader)
        path = feed.cache_path()
        run = version(args.reader)
        if args.command == "doctor":
            doctor(feed, path, run)
        else:
            run_bot(feed, path, run)
