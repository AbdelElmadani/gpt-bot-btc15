from contextlib import redirect_stdout
import io
import json
import sqlite3
import unittest

from calm import EXTRA, compare, controls, snapshot
from calm_replay import classify, audit
from gates import decisions
from study import init, pnl


class Reader:
    CALM = None

    def read(self, path, sql, args):
        return self.db.execute(sql, args).fetchall()


class TestCalm(unittest.TestCase):
    def setUp(self):
        self.feed = Reader()
        self.db = self.feed.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE decisions(published, ticker, target, status, detail, version)")
        self.market = dict(ticker="K",target=10000)
        self.event = dict(ticker="K", opened=0, close=900, checked=780, target=10000, ask=.97,
                          plans={"no_orange":"PAPER_BUY"}, initial={"side":"UP"},
                          prices=[[i,10050] for i in range(418,781)], calm=["RED","GREEN"])

    def insert(self, at, ticker="K", status="GREEN"):
        self.db.execute("INSERT INTO decisions VALUES(?,?,?,?,?,?)",
                        (at,ticker,10000,status,json.dumps(dict(reversals=31,
                         recoveryApplied=True)), "market-calm-15m-v4"))

    def test_snapshot_cutoff(self):
        self.insert(7)
        self.insert(10.01,status="RED")
        reading = snapshot(self.feed,self.market,10)
        self.assertEqual(reading["status"],"GREEN")
        self.assertTrue(reading["recovered"])
        self.assertEqual(reading["reversals"],31)
        self.assertEqual(snapshot(self.feed,self.market,14)["status"],"UNKNOWN")

    def test_no_fallback(self):
        self.insert(9)
        self.insert(10,"OTHER")
        self.assertEqual(snapshot(self.feed,self.market,10)["reason"],"mismatch")

    def test_missing(self):
        self.db.execute("DROP TABLE decisions")
        self.assertEqual(snapshot(self.feed,self.market,10)["status"],"UNKNOWN")

    def test_transitions(self):
        for pair, expected in [
            (["GREEN","GREEN"],("PAPER_BUY","PAPER_BUY")),
            (["RED","GREEN"],("PAPER_BUY","CALM")),
            (["GREEN","RED"],("CALM","CALM")),
            (["RED","RED"],("CALM","CALM")),
            (["UNKNOWN","GREEN"],("PAPER_BUY","UNKNOWN_CALM")),
            (["GREEN","UNKNOWN"],("UNKNOWN_CALM","UNKNOWN_CALM"))]:
            self.assertEqual(tuple(controls("PAPER_BUY",pair).values()),expected)

    def test_no_double_credit(self):
        for reason in ("WARNING","ORANGE","UNKNOWN_S5","DEPTH"):
            self.assertEqual(controls(reason,["RED","RED"]),dict.fromkeys(EXTRA,reason))

    def test_uses_route_pair(self):
        e = dict(nearest=21, s5="PASS", calm=["RED","GREEN"],
                 zone={"flags":{"route_pair":False}})
        d = decisions(e)
        self.assertEqual(d["orange_calm"],"ORANGE")
        self.assertEqual(d["route_calm_both"],"CALM")
        self.assertEqual(d["route_calm_final"],"PAPER_BUY")

    def test_history_prefix(self):
        self.assertEqual(classify(self.event),"missing_coverage")
        self.db.execute("CREATE TABLE raw_prices(ts,price)")
        self.db.executemany("INSERT INTO raw_prices VALUES(?,?)",[(i,10050) for i in range(360,418)])
        self.assertEqual(classify(self.event,self.db),("backfilled",False))
        self.db.execute("INSERT INTO raw_prices VALUES(500,10001)")
        self.assertEqual(classify(self.event,self.db),("backfilled",False))
        self.db.execute("UPDATE raw_prices SET price=10001 WHERE ts=400")
        self.assertEqual(classify(self.event,self.db),("backfilled",True))

    def test_audit(self):
        init(self.db)
        self.event["prices"] = [[i,10050] for i in range(360,781)]
        self.db.execute("INSERT INTO markets(ticker,version,events,result) VALUES(?,?,?,?)",
                        ("K","v",json.dumps(self.event),"no"))
        self.db.execute("""CREATE VIEW study AS SELECT ticker, version, 'x' experiment,
                         events event, result, 900 close, 'DONE' state FROM markets""")
        with redirect_stdout(io.StringIO()) as out:
            audit(self.db)
        self.assertIn("route_calm_both 0 0 0 1 0 100",out.getvalue())

    def test_common_pairs(self):
        rows=[]
        for states,outcome in [(["RED","GREEN"],"no"),(["GREEN","RED"],"yes"),
                               (["UNKNOWN","GREEN"],"no"),(["RED","RED"],None)]:
            plans=dict(route_pair="PAPER_BUY",**controls("PAPER_BUY",states))
            rows.append(("K",{"x":dict(self.event,plans=plans,calm=states,first=self.event["initial"])},outcome))
        with redirect_stdout(io.StringIO()) as out:
            compare(rows, ["x"], pnl)
        self.assertIn("eligible_settled 2",out.getvalue())
        self.assertIn("route_calm_both 0 0 1 1 3.09 100",out.getvalue())
        self.assertIn("route_calm_final 0 1 1 0 3.09 0",out.getvalue())
