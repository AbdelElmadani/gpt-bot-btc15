"""One fixed day of paper inputs. All source databases are read-only."""
import argparse
from contextlib import closing
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time

from study import adapter, DB, ROOT

SLOT = 900
N = 96
OUT = ROOT/"sample-v1"
READER = Path.home()/"btc15-clean-v1/sources.py"
FIELDS = {
    "prices": "ts,price",
    "signals": "published,signal,cb_move,lead,cb_age_ms,brti_age_ms,cb_price,brti_price,brti_move",
    "calm": "published,status,target",
    "quotes": "observed,requested,received,yes_ask,no_ask,status",
}


def read(path, sql, params=()):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
        return db.execute(sql, params).fetchall()


def slot(now):
    return int(now//SLOT)*SLOT


def sources(feed, start, study=DB):
    end = start+SLOT
    markets = read(feed.CALM, "SELECT ticker,target FROM market_targets WHERE opened=? AND closed=? LIMIT 2",
                   (start,end))
    if len(markets) != 1:
        return dict(opened=start,closed=end,issues=["market_missing_or_ambiguous"])
    key,target = markets[0]
    data = dict(ticker=key,target=target,opened=start,closed=end,issues=[])
    for name,path,table in (("prices",feed.CALM,"raw_prices"),("signals",feed.SIGNALS,"signals"),
                            ("calm",feed.CALM,"decisions")):
        fields = FIELDS[name]
        ts = fields.split(",")[0]
        clause = " AND ticker=? AND version='market-calm-15m-v4'" if name=="calm" else ""
        params = (start,end,key) if name=="calm" else (start,end)
        data[name] = read(path,f"SELECT {fields} FROM {table} WHERE {ts}>=? AND {ts}<?"
                          +clause+f" ORDER BY {ts} LIMIT 20001",params)
        if len(data[name])>20000:
            raise ValueError("unexpected input rate")
    study_rows = read(study,"SELECT version,events,result FROM markets WHERE ticker=? AND closes=?",
                      (key,end))
    if study_rows:
        version,events,result = study_rows[0]
        data.update(version=version,events=json.loads(events))
        if result in ("yes","no"):
            data.update(result=result,result_source="paper")
    else:
        data["issues"].append("missing_decisions")
    return data


def observe(feed, path, market, quotes):
    q = feed.quote(path, market)
    if not quotes or q["received"]!=quotes[-1][2]:
        quotes.append([time.time(), q["requested"], q["received"], q["yes_ask"], q["no_ask"], q["status"]])


def complete(data, quotes, feed):
    if "ticker" not in data:
        return data
    data["quotes"] = quotes
    data["coverage"] = {}
    for name,limit in (("prices",2.01),("signals",.35),("calm",3),("quotes",1.5)):
        times = [data["opened"]]+[r[0] for r in data[name]]+[data["closed"]]
        gap = max(b-a for a,b in zip(times,times[1:]))
        data["coverage"][name] = dict(count=len(times)-2,max_gap=round(gap,4))
        if gap>limit or any(a>b for a,b in zip(times,times[1:])):
            data["issues"].append(name+"_gap")
    if "result" not in data:
        try:
            result = feed.result(data["ticker"])
        except (OSError, ValueError, KeyError, TypeError):
            result = None
        if result in ("yes","no"):
            data.update(result=result,result_source="public_final")
        else:
            data["issues"].append("pending_result")
    data["captured_at"] = time.time()
    return data


def encode(obj):
    return json.dumps(obj,allow_nan=False,separators=(",",":"),sort_keys=True).encode()


def write(path, block):
    if shutil.disk_usage(path.parent).free < 1536*1024**2+len(block):
        raise SystemExit("Disk reserve reached")
    used = sum(p.stat().st_size for p in path.parent.iterdir() if p.is_file())
    if used+len(block)>500*1024**2:
        raise SystemExit("Sample limit reached")
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(block)
    tmp.replace(path)


def archive(folder, data):
    path = folder/(str(data["opened"])+".json.gz")
    if path.exists():
        raise FileExistsError(path)
    write(path,gzip.compress(encode(data),compresslevel=3,mtime=0))


def index(folder, seal=False):
    meta = json.loads((folder/"sample.json").read_bytes())
    items = []
    issues = {}
    for i in range(N):
        t = meta["start"]+SLOT*i
        path = folder/(str(t)+".json.gz")
        if not path.exists():
            continue
        raw = path.read_bytes()
        rec = json.loads(gzip.decompress(raw))
        if (rec["opened"],rec["closed"]) != (t,t+SLOT):
            raise ValueError("Slot mismatch")
        for issue in rec["issues"]:
            issues[issue] = issues.get(issue,0)+1
        items.append(dict(file=path.name,sha256=hashlib.sha256(raw).hexdigest(),
                          ticker=rec.get("ticker"),issues=rec["issues"],bytes=len(raw)))
    manifest = encode(dict(sample=meta,slots=items))
    dest = folder/"manifest.json"
    if dest.exists() and dest.read_bytes()!=manifest:
        raise ValueError("Changed sample")
    if seal and not dest.exists():
        if len(items)!=N:
            raise ValueError("Missing slot files")
        write(dest,manifest)
    print("slots",len(items),"of",N,"markets",sum(bool(i["ticker"]) for i in items),
          "MiB",round(sum(i["bytes"] for i in items)/1024**2,2),"issues",issues,
          "sealed",dest.exists(),"start UTC epoch",meta["start"])


def check(feed, path):
    now = time.time()
    m = feed.market(now)
    if not m or m["opened"]!=slot(now) or m["close"]!=slot(now)+SLOT:
        raise SystemExit("No matching 15-minute slot")
    observe(feed,path,m,[])
    data = sources(feed,slot(now))
    for key in ("prices","signals","calm"):
        if not data.get(key) or not 0<=time.time()-data[key][-1][0]<=5:
            raise SystemExit("Missing or stale "+key)
    print("Source check OK",m["ticker"],"available rows",
          {k:len(data[k]) for k in ("prices","signals","calm")},flush=True)


def run(feed,path):
    if (OUT/"manifest.json").exists():
        return index(OUT)
    meta = OUT/"sample.json"
    if not meta.exists():
        check(feed,path)
        write(meta,encode(dict(schema=1,start=slot(time.time())+SLOT,slots=N,
                               seconds=SLOT,fields=FIELDS,book="review snapshots only")))
    start = json.loads(meta.read_bytes())["start"]
    print("First open",start,"last close",start+N*SLOT,flush=True)
    quotes = {}
    market = None
    identity = {}
    next_slot = start
    while next_slot<start+N*SLOT:
        now = time.time()
        t = slot(now)
        if start<=t<start+N*SLOT:
            try:
                if not market or market["opened"]!=t:
                    market = feed.market(now)
                if market and market["opened"]==t and market["close"]==t+SLOT:
                    identity.setdefault(t,(market["ticker"],market["target"]))
                    observe(feed,path,market,quotes.setdefault(t,[]))
            except (OSError,sqlite3.Error,KeyError,ValueError,TypeError):
                pass  # Missing snapshots are measured in coverage.
        if now>=next_slot+SLOT+30:
            if not (OUT/(str(next_slot)+".json.gz")).exists():
                record = sources(feed,next_slot)
                tape = quotes.pop(next_slot,[])
                if tape and identity.pop(next_slot,None)!=(record.get("ticker"),record.get("target")):
                    tape = []
                    record["issues"].append("market_changed")
                data = complete(record,tape,feed)
                archive(OUT,data)
                print("Archived",next_slot,data["issues"],flush=True)
            next_slot += SLOT
        time.sleep(.25 if now>=start else min(5,start-now))
    index(OUT,seal=True)


if __name__=="__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command",choices=("check","run","status"))
    command = parser.parse_args().command
    if command=="status":
        index(OUT)
    else:
        reader = adapter(READER)
        cache = reader.cache_path()
        if command=="check":
            check(reader,cache)
        else:
            OUT.mkdir(parents=True,exist_ok=True)
            with (OUT/"capture.lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                run(reader,cache)
