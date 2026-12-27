"""Audit initial direction and waiting cost separately across legacy exports."""
from collections import Counter
import json
import sys


def audit(paths):
    records, trades, conflicts = {}, {}, set()
    for path in paths:
        with open(path) as stream:
            data = json.load(stream)["data"]
        for item in data.get("protectionDecisions", []):
            if item["key"].startswith("paper_prevent5:"):
                k, row = item["ticker"], item["record"]
                if records.setdefault(k, row) != row:
                    conflicts.add(k)
        for t in data.get("paperTrades", []):
            if t.get("official_result") in ("yes","no"):
                key = t["market_ticker"], t["id"]
                result = t["official_result"]
                if trades.setdefault(key, result) != result:
                    conflicts.add(key[0])
    rows = [r for k,r in records.items() if k not in conflicts]
    print("Reviews", len(rows), "excluded conflicts", len(conflicts))
    for label in ["ALL"] + sorted({r["policy"] for r in rows}):
        group = [r for r in rows if label in ("ALL",r["policy"])]
        print(label, len(group))
        for reason in ("SKIP_WARNING","SKIP_RECHECK"):
            blocked = [r for r in group if r["status"] == reason]
            known = [r for r in blocked if r.get("holdOutcome") in ("WIN","LOSS")
                     and r.get("holdPnl") is not None]
            print(reason, Counter(r["holdOutcome"] for r in known), "unknown",
                  len(blocked)-len(known), "avoided minus missed at first ask",
                  round(-sum(r["holdPnl"] for r in known),2))
            if label == "ALL":
                for r in known:
                    if r["holdOutcome"] == "LOSS":
                        w = r.get("warning") or {}
                        print(r["ticker"],r["originalRoute"],r["side"],
                              round(r["close"]-r["start"],2),
                              round(w["published"]-r["start"],3) if w else "-",
                              w.get("cb_move"),w.get("lead"))
        buys = [r for r in group if r["status"] == "BOUGHT"]
        costs = []
        paid_more = paid_less = losses = 0
        for r in buys:
            result = trades.get((r["ticker"],r["tradeId"]))
            if not result or not r.get("actualAsk"):
                continue
            won = (r["side"] == "UP") == (result == "yes")
            paid_more += r["actualAsk"] > r["originalAsk"]
            paid_less += r["actualAsk"] < r["originalAsk"]
            losses += not won
            costs.append(r["stake"]*(1/r["actualAsk"]-1/r["originalAsk"]) if won else 0)
        print("Higher ask",paid_more,"lower",paid_less,"unchanged",len(costs)-paid_more-paid_less,"loss directions",losses)
        print("Bought",len(buys),"settled pairs",len(costs),"gross wait delta",round(sum(costs),2))


if __name__ == "__main__":
    audit(sys.argv[1:])
