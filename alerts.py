"""Telegram for recorded V6 paper decisions. No access to live credentials."""
import argparse
import fcntl
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, build_opener

from study import DB, ROOT, STAKE, pnl
from v6 import PLAN

TITLE = "🤖 GPT BTC15\n"
PAPER_ENV = Path.home() / "btc15-smart-bot" / ".env"


def credentials(path=PAPER_ENV):
    values = {}
    for line in path.read_text().splitlines():
        match = re.fullmatch(
            r"""\s*(?:export\s+)?TELEGRAM_(BOT_TOKEN|CHAT_ID|ENABLED)\s*=\s*(['"]?)([\w:@-]+)\2\s*(?:#.*)?""", line)
        if match:
            values[match[1]] = match[3]
    token = values.get("BOT_TOKEN", "")
    chat = values.get("CHAT_ID", "")
    if (not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token)
            or not re.fullmatch(r"-?\d+|@[A-Za-z0-9_]+", chat)
            or values.get("ENABLED","true").lower() not in ("true","1","on","yes")):
        raise SystemExit("Check paper Telegram settings")
    return token, chat


def source_line(event):
    audit = event.get("v6_fallback")
    if audit is not None:
        age = audit.get("original_age")
        line = "BRTI stale" + (f" {age:.3f}s" if age is not None else "")
        if audit.get("final") and audit.get("age") is not None:
            return line + f' → S5 fallback {audit["age"]:.3f}s'
        return line + " | S5 fallback unavailable"
    if event.get("price_age") is not None:
        return f'BRTI primary | age {event["price_age"]:.3f}s'
    if event.get("initial_price_age") is not None:
        return f'BRTI initial only | age {event["initial_price_age"]:.3f}s'
    return "No final price review"


def notice(event, ticker, close, result, now):
    plans = event.get("plans", {})
    # Shared stops can precede review. Never substitute a V1 buy for missing V6.
    action = plans.get(PLAN, event.get("stop"))
    if not action and plans and now >= close:
        action = "V6_UNAVAILABLE"
    if not action:
        return
    if action == "PAPER_BUY":
        if now < close:
            kind, label = "buy", "🟢 PAPER BUY"
        elif result in ("yes","no"):
            value = pnl(event,result)
            won = (event["first"]["side"] == "UP") == (result == "yes")
            label = ("✅ WIN" if won else "🔴 LOSS")+f" | PAPER {value:+.2f} USD gross"
            kind = "final"
        else:
            return
    elif now >= close:
        kind, label = "final", "⚪ NO TRADE | PAPER\nReason "+action
    else:
        return
    lines = [label, ticker, "V6 | " + source_line(event)]
    if event.get("failed_poll_runs"):
        lines.append(f'Failed polls {event["misses"]} in {event["failed_poll_runs"]} runs | Last {event.get("issue","unknown")}')
    elif event.get("misses"):
        lines.append(f'Feed misses {event["misses"]} | Last {event.get("issue","unknown")}')
        if action == "PAPER_BUY":
            lines.append("GAPS | Separate from clean sample")
    audit = event.get("v6_fallback")
    c = audit.get("final") if audit is not None else event.get("final") or event.get("first")
    if c:
        lines.extend([f'{c["side"]} | {c["route"]} | {c["seconds"]:.1f}s left',
                      f'Score {c["score"]:.2f} | Distance ${c["distance"]:+.2f}'])
    if event.get("ask") is not None:
        lines.append(f'Ask {event["ask"]:.4f} | Top qty {event["depth"]:.2f}')
    if action == "PAPER_BUY":
        lines.append(f"Paper stake ${STAKE}")
    zone = audit.get("zone") if audit is not None else event.get("v5_zone")
    if zone:
        lines.append(f'Orange nearest ${zone["nearest"]:.2f}')
    if event.get("calm"):
        detail = audit.get("s5") if audit is not None else event.get("v5_s5") or event.get("s5_detail")
        status = (detail or {}).get("status", "unchecked")
        lines.append("Info | Calm "+" → ".join(event["calm"])+" | S5 "+status)
    return kind, TITLE+"\n".join(lines)


def setup(out, now):
    with out:
        out.execute("CREATE TABLE IF NOT EXISTS progress(start REAL, cursor INTEGER)")
        out.execute("""CREATE TABLE IF NOT EXISTS queue(
            id TEXT PRIMARY KEY, body TEXT, expires REAL, status TEXT DEFAULT 'ready')""")
        if not out.execute("SELECT 1 FROM progress").fetchone():
            out.execute("INSERT INTO progress VALUES(?,0)", (now,))
            out.execute("INSERT INTO queue(id,body) VALUES('start',?)",
                        (TITLE+"🟢 PAPER ONLY | Notifications enabled\nV6 · "+PLAN,))


def scan(db, out, now):
    start, cursor = out.execute("SELECT start,cursor FROM progress").fetchone()
    rows = db.execute("""SELECT rowid,ticker,closes,events,result FROM markets
                         WHERE rowid>? AND closes>? ORDER BY rowid""",(cursor,start)).fetchall()
    advance = True
    with out:
        for rid,ticker,close,payload,result in rows:
            event = json.loads(payload).get("v1",{})
            msg = notice(event,ticker,close,result,now)
            if msg:
                kind, body = msg
                if kind != "buy" or event["at"] >= start:
                    out.execute("INSERT OR IGNORE INTO queue(id,body,expires) VALUES(?,?,?)",
                                (ticker+"/"+kind, body, close if kind=="buy" else None))
            if not msg or msg[0] != "final":
                advance = False
            if advance:
                cursor = rid
        out.execute("UPDATE progress SET cursor=?", (cursor,))


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def deliver(out, auth, now):
    with out:
        out.execute("UPDATE queue SET status='expired' WHERE status='ready' AND expires<=?",(now,))
        item = out.execute("SELECT id,body FROM queue WHERE status='ready' ORDER BY rowid LIMIT 1").fetchone()
        if not item:
            return 0
        key, body = item
        # Persist the attempt before sending. Never automatically repeat an ambiguous POST.
        out.execute("UPDATE queue SET status='uncertain' WHERE id=?", (key,))
    token, chat = auth
    delay, state = 0, "uncertain"
    try:
        data = urlencode({"chat_id":chat,"text":body}).encode()
        with build_opener(DirectOnly).open("https://api.telegram.org/bot"+token+"/sendMessage",
                                           data, timeout=12) as response:
            if json.load(response).get("ok") is True:
                state = "sent"
    except HTTPError as exc:
        if exc.code == 429:
            state, delay = "ready", 60
            try:
                delay = max(5,int(json.load(exc)["parameters"]["retry_after"]))
            except Exception:
                pass
        elif 400 <= exc.code < 500:
            state = "rejected_"+str(exc.code)
    except Exception:
        pass  # URL exceptions may contain the bot token.
    with out:
        out.execute("UPDATE queue SET status=? WHERE id=?",(state,key))
    print("Telegram", key, state, flush=True)
    return delay


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("check","run"))
    command = parser.parse_args().command
    auth = credentials()
    db = sqlite3.connect(DB.as_uri()+"?mode=ro", uri=True, timeout=1)
    db.execute("SELECT rowid,ticker,closes,events,result FROM markets LIMIT 1").fetchone()
    if command == "check":
        print("Paper settings and study readable. No message sent.")
        return
    with (ROOT/"telegram.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        out = sqlite3.connect(ROOT/"telegram.sqlite3")
        setup(out,time.time())
        retry = 0
        while True:
            try:
                scan(db,out,time.time())
                if time.time() >= retry:
                    delay = deliver(out,auth,time.time())
                    retry = time.time()+delay
            except sqlite3.OperationalError:
                print("Telegram database unavailable", flush=True)
            time.sleep(2)


if __name__ == "__main__":
    os.umask(0o077)
    main()
