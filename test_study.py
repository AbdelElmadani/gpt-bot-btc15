import io
import sqlite3
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from study import init, tick, interrupt, report, settle, pnl
from score import evaluate, threshold, KNOTS
from gates import orange, s5, decisions
import json


class Feed:
    price = 10055
    depth = 120
    status = "GREEN"

    def quote(self, path, m):
        return dict(received=self.now, yes_ask=.97, no_ask=.96)

    def prices(self, at, n):
        return [(at-i, self.price) for i in range(n, -1, -1)]

    def calm(self, m, at):
        return self.status

    def signals(self, start, at):
        return [(start+i/10, "NEUTRAL", 0, 0, 5, 5) for i in range(51)]

    def get(self, k, book):
        return {"orderbook_fp": {"no_dollars":[["0.03",self.depth]],
                                 "yes_dollars":[["0.04",self.depth]]}}

    def result(self, k):
        return "no"


class Study(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        init(self.db)
        self.feed = Feed()

    def step(self, t, started=0):
        self.feed.now = t
        m = dict(ticker="test", target=10000, opened=0, close=900)
        tick(self.db, self.feed, None, m, started, "one", lambda:t)
        return json.loads(self.db.execute("SELECT events FROM markets").fetchone()[0])

    def test_boundaries(self):
        for t, n in [(145,5),(145.01,8),(200,8),(200.01,11),(210,11),(210.01,12),(450,12)]:
            self.assertEqual(threshold("v1", t)[1], n)
        for t in [0, .481, 10, 450.1]:
            self.assertIsNone(threshold("smooth", t))

    def test_smooth(self):
        for i,(t,v) in enumerate(KNOTS[1:],1):
            self.assertEqual(threshold("smooth", t)[1], v)
            if i<len(KNOTS)-1:
                self.assertAlmostEqual(threshold("smooth", t-.0001)[1],
                                       threshold("smooth", t+.0001)[1], places=3)
        self.assertEqual(threshold("smooth", 155)[1], 6.75)

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            evaluate("smooth", float("nan"), 1000, 120)
        self.assertFalse(evaluate("v1", 1000, 1000, 100)["eligible"])

    def test_clocks(self):
        self.assertFalse(self.step(790)["normal6"])
        self.assertEqual(self.step(795)["v1"]["plans"]["orange_calm"], "PAPER_BUY")
        self.step(800)
        self.step(805)
        self.assertEqual(self.step(820)["normal6"]["start"], 820)
        self.assertEqual(self.step(825)["normal6"]["plans"]["orange"], "PAPER_BUY")
        self.assertEqual(self.step(826)["v1"]["start"],790)
        settle(self.db, self.feed, 904)
        with redirect_stdout(io.StringIO()) as buf:
            report(self.db)
        self.assertIn("v1 0 1 -100",buf.getvalue())

    def test_startup(self):
        self.assertEqual(self.step(790, 200)["v1"]["stop"], "STARTUP")

    def test_direction_change(self):
        self.step(790)
        self.feed.price=9940
        self.assertEqual(self.step(795)["v1"]["stop"],"RECHECK")

    def test_depth(self):
        self.step(790)
        self.feed.depth=99
        self.assertEqual(self.step(795)["v1"]["stop"],"DEPTH")

    def test_calm(self):
        self.feed.status="RED"
        self.step(790)
        self.feed.status="GREEN"
        plans=self.step(795)["v1"]["plans"]
        self.assertEqual(plans["orange_calm"],"CALM")
        self.assertEqual(plans["orange"],"PAPER_BUY")

    def test_missing_data(self):
        self.step(790)
        with patch.object(self.feed, "get",side_effect=TimeoutError):
            self.assertEqual(self.step(795)["v1"]["stop"],"UNKNOWN_TimeoutError")

    def test_zone(self):
        rows=[(i,10000 if i<90 else 10023) for i in range(451)]
        self.assertEqual(orange(rows,10000,0,450),23)
        rows[90]=(90,9978)
        self.assertEqual(orange(rows,10000,0,450),22)
        self.assertIsNone(orange(rows[:-2],10000,0,450))
        d=dict(nearest=22,s5="PASS",calm=["GREEN"]*2)
        self.assertEqual(decisions(d)["orange"],"ORANGE")
        rows += [(i,10023) for i in range(451,512)]
        self.assertEqual(orange(rows,10000,0,511),23)

    def test_s5(self):
        rows=self.feed.signals(0,5)
        rows[2]=(.2,"DOWN_WARNING",-5,-10,0,0)
        self.assertEqual(s5(rows,0,5,"UP"),"WARNING")
        self.assertEqual(s5(rows,0,5,"DOWN"),"PASS")
        self.assertEqual(s5(rows[5:],0,5,"UP"),"UNKNOWN_S5")
        self.assertEqual(s5(rows*2,0,5,"UP"),"UNKNOWN_S5")

    def test_no_duplicate(self):
        events=self.step(790)
        interrupt(events)
        self.assertTrue(all(e["stop"]=="INTERRUPTED" for e in events.values()))

    def test_payout(self):
        event=dict(first=dict(side="DOWN"),ask=.97)
        self.assertEqual(pnl(event,"no"),3.09)
        self.assertEqual(pnl(event,"yes"),-100)

    def test_late_review(self):
        self.step(790)
        self.assertEqual(self.step(797)["v1"]["stop"], "LATE")

    def test_gap_excluded(self):
        with patch.object(self.feed,"quote",side_effect=ValueError):
            self.step(789)
        self.step(790)
        self.assertEqual(self.step(795)["v1"]["misses"],1)

    def test_cutoff(self):
        self.assertEqual(self.step(885)["v1"]["stop"],"NO_SIGNAL")

    def test_independent_score_changes(self):
        self.assertEqual(threshold("normal55", 130)[1], 5.5)
        self.assertEqual(threshold("normal6", 130)[1], 6)
        self.assertEqual(threshold("early75", 190)[1], 7.5)
        self.assertEqual(threshold("early75", 201)[1], 11)
        self.assertEqual(threshold("very13", 360)[1], 13)
