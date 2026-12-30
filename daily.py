"""Rolling paper input archives. Only reads feeds and the existing study."""
import argparse
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import recorder as r

ROOT = r.ROOT / "daily-v1"
DAY = r.N * r.SLOT
KEEP = 7
RESERVE = 1536 * 1024**2


def name(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("BTC15-%Y-%m-%d_%H%MZ")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def space(extra=0):
    if shutil.disk_usage(ROOT).free < RESERVE + extra:
        raise RuntimeError("Recording paused: 1.5 GiB free-space reserve")


def save(state):
    tmp = ROOT / "state.tmp"
    with tmp.open("wb") as f:
        f.write(r.encode(state))
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(ROOT / "state.json")


def current(now):
    path = ROOT / "state.json"
    if path.exists():
        return json.loads(path.read_bytes())
    state = dict(start=r.slot(now)+r.SLOT, sealed=[])
    save(state)
    return state


def work(start):
    return ROOT / (name(start)+".open")


def prepare(start):
    folder = work(start)
    folder.mkdir(exist_ok=True)
    meta = dict(schema=1, start=start, slots=r.N, seconds=r.SLOT,
                fields=r.FIELDS, book="review snapshots only")
    p = folder/"sample.json"
    if not p.exists():
        r.write(p, r.encode(meta))
    if json.loads(p.read_bytes()) != meta:
        raise ValueError("Unexpected daily metadata")
    return folder


def verify(path, folder):
    manifest = (folder/"manifest.json").read_bytes()
    items = json.loads(manifest)["slots"]
    with zipfile.ZipFile(path) as z:
        expected = ["sample.json","manifest.json"] + [i["file"] for i in items]
        if len(items) != r.N or sorted(z.namelist()) != sorted(expected):
            raise ValueError("Unexpected ZIP contents")
        if z.read("manifest.json") != manifest or z.read("sample.json") != (folder/"sample.json").read_bytes():
            raise ValueError("Daily manifest mismatch")
        for i in items:
            if hashlib.sha256(z.read(i["file"])).hexdigest() != i["sha256"]:
                raise ValueError("Daily slot checksum mismatch")


def cleanup(state):
    # Only remove staging data for published ZIPs, and expire files we created.
    for item in state["sealed"]:
        folder = work(item["start"])
        if folder.exists():
            path = ROOT / (name(item["start"])+".zip")
            if digest(path) != item["sha256"]:
                raise ValueError("Published ZIP changed; keeping staging files")
            for i in range(r.N):
                (folder / f'{item["start"]+i*r.SLOT}.json.gz').unlink(missing_ok=True)
            for fn in ("manifest.json","sample.json"):
                (folder/fn).unlink(missing_ok=True)
            folder.rmdir()
    while len(state["sealed"]) > KEEP:
        item = state["sealed"][0]
        path = ROOT / (name(item["start"])+".zip")
        if path.exists():
            if path.is_symlink() or digest(path) != item["sha256"]:
                raise ValueError("Refusing to rotate modified ZIP")
            path.unlink()
        state["sealed"].pop(0)
        save(state)


def seal(state):
    start = state["start"]
    folder = work(start)
    r.index(folder, seal=True)
    out = ROOT / (name(start)+".zip")
    tmp = out.with_suffix(".part")
    tmp.unlink(missing_ok=True)
    if not out.exists():
        files = [folder/"sample.json",folder/"manifest.json"]
        files += [folder/f"{start+i*r.SLOT}.json.gz" for i in range(r.N)]
        space(sum(p.stat().st_size for p in files) + 1024**2)
        # Market members are already gzip compressed. Avoid a second compression pass.
        with zipfile.ZipFile(tmp, "x", zipfile.ZIP_STORED) as z:
            for p in files:
                z.write(p, p.name)
        verify(tmp, folder)
        with tmp.open("rb") as f:
            os.fsync(f.fileno())
        os.link(tmp, out)  # Never overwrite another archive.
        tmp.unlink()
    else:
        verify(out, folder)
    checksum = digest(out)
    state["sealed"].append(dict(start=start,sha256=checksum))
    state["start"] += DAY
    save(state)
    print("Verified",out.name,checksum,flush=True)
    cleanup(state)


def finish(state, feed, t, tape, identity):
    folder = work(state["start"])
    dest = folder/f"{t}.json.gz"
    if not dest.exists():
        data = r.sources(feed,t)
        if tape and identity != (data.get("ticker"),data.get("target")):
            tape = []
            data["issues"].append("market_changed")
        if not tape:
            data["issues"].append("no_live_quotes")
        data = r.complete(data,tape,feed)
        r.archive(folder,data)
        print("Archived",t,data["issues"],flush=True)
    if t+r.SLOT == state["start"]+DAY:
        seal(state)
        prepare(state["start"])


def run(feed,path):
    state = current(time.time())
    cleanup(state)
    first = state["start"]
    folder = prepare(first)
    cursor = first
    while cursor < first+DAY and (folder/f"{cursor}.json.gz").exists():
        cursor += r.SLOT
    if cursor == first+DAY:
        seal(state)
        prepare(cursor)
    print("Daily recorder UTC", name(first), "next slot",cursor,flush=True)
    tapes, identities = {}, {}
    future = market = None
    # Sample the new slot while the previous one settles, compresses and seals.
    with ThreadPoolExecutor(max_workers=1) as writer:
        while True:
            now = time.time()
            t = r.slot(now)
            if t >= cursor:
                try:
                    if not market or market["opened"] != t:
                        market = feed.market(now)
                    if market and market["opened"] == t and market["close"] == t+r.SLOT:
                        identities.setdefault(t,(market["ticker"],market["target"]))
                        r.observe(feed,path,market,tapes.setdefault(t,[]))
                except (ValueError,KeyError,TypeError,OSError,sqlite3.Error):
                    pass  # recorder.complete flags data gaps, never synthesizes quotes.
            if future is not None and future.done():
                future.result()
                future = None
            if future is None and now >= cursor+r.SLOT+30:
                future = writer.submit(finish,state,feed,cursor,tapes.pop(cursor,[]),
                                       identities.pop(cursor,None))
                cursor += r.SLOT
            time.sleep(.25 if t >= cursor else min(2,max(.05,cursor-now)))


def status():
    path = ROOT/"state.json"
    if not path.exists():
        print("No daily recording initialized")
        return
    state = json.loads(path.read_bytes())
    start = state["start"]
    folder = work(start)
    print("UTC", name(start), "to",name(start+DAY), "slots",
          len(list(folder.glob("*.json.gz"))),"/",r.N)
    for item in state["sealed"]:
        p = ROOT/(name(item["start"])+".zip")
        if p.exists():
            print(p.name,round(p.stat().st_size/1024**2,2),"MiB",item["sha256"])
        else:
            print("Missing",p.name)
    print("Free GiB",round(shutil.disk_usage(ROOT).free/1024**3,2))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command",choices=("run","check","status"))
    cmd = parser.parse_args().command
    if cmd == "status":
        status()
    else:
        ROOT.mkdir(parents=True,exist_ok=True)
        feed = r.adapter(r.READER)
        path = feed.cache_path()
        if cmd == "check":
            space()
            r.check(feed,path)
        else:
            with (ROOT/"daily.lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
                run(feed,path)
