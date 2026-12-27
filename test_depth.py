import io
import json
import unittest
from contextlib import redirect_stdout

import test_study
from depth import measure, needs_result
from depth_replay import audit
from study import settle, report


def book(*rows):
    return {"orderbook_fp": {"no_dollars": list(rows)}}


THIN = book([".029","50"],[".030","60"])


class Depth(unittest.TestCase):
    def test_price_caps(self):
        data = measure(THIN, "UP")
        self.assertEqual(data["reason"], "THIN")
        cases = data["cases"]
        self.assertEqual(cases["top"]["short_usd"], 41.8)
        extra = cases["plus_1"]
        self.assertEqual(extra["levels"], 2)
        self.assertEqual(extra["worst"], .971)
        self.assertAlmostEqual(extra["avg"], 100/(60+41.8/.971))
        self.assertEqual(extra["upside"], 3.05)

    def test_larger_caps(self):
        for bid, expected in [(".028",[False,False,True,True]),
                              (".025",[False,False,False,True]),
                              (".0249",[False]*4)]:
            cases = measure(book([".03",1],[bid,200]),"UP")["cases"]
            self.assertEqual([c["full"] for c in cases.values()], expected)

    def test_legacy_and_exact_boundary(self):
        data = measure({"orderbook":{"yes":[[20,125]],"no":[]}}, "DOWN")
        self.assertEqual(data["ask"], .8)
        self.assertEqual(data["reason"], "FULL")
        self.assertTrue(all(c["levels"] == 1 for c in data["cases"].values()))

    def test_bad_data(self):
        for payload in ({}, book([".03",0]), book(["NaN",1]), book([1,1]),
                        book([".03",1],[".030",2]), book([1]), book([.03,"Inf"])):
            with self.assertRaises(ValueError):
                measure(payload,"UP")
        with self.assertRaises(ValueError):
            measure(THIN, "DOWN")

    def test_empty_guard(self):
        self.assertEqual(measure(book(),"UP")["reason"], "EMPTY")
        self.assertEqual(measure(book([.6,500]),"UP")["reason"], "ASK_GUARD")


class Integration(unittest.TestCase):
    def setUp(self):
        c = self.c = test_study.Study()
        c.setUp()
        self.addCleanup(c.doCleanups)
        c.feed.get = lambda k, book: THIN
        c.step(790)

    def test_shadow_only_settlement(self):
        c = self.c
        event = c.step(795)["v1"]
        self.assertEqual(set(event["plans"].values()), {"DEPTH"})
        self.assertTrue(needs_result(event))
        c.feed.result = lambda k: "yes"
        with redirect_stdout(io.StringIO()) as buf:
            settle(c.db, c.feed, 904)
            report(c.db)
        self.assertIn("plus_1 1 0 1 0 3.05 3.05",buf.getvalue())

    def test_red(self):
        self.c.feed.status = "RED"
        self.assertFalse(needs_result(self.c.step(795)["v1"]))

    def test_no_s5(self):
        self.c.feed.signals = lambda a,b: []
        self.assertFalse(needs_result(self.c.step(795)["v1"]))

    def test_late(self):
        self.assertFalse(needs_result(self.c.step(797)["v1"]))

    def test_history(self):
        db = self.c.db
        db.execute("CREATE TABLE study(experiment,version,event,result,state)")
        for payload in [THIN,book(),{}]:
            data = dict(book=payload,initial=dict(side="UP"),failure="SKIP_NO_DEPTH")
            db.execute("INSERT INTO study VALUES('a','b',?,'no','DONE')",(json.dumps(data),))
        counts = audit(db)["a","b"]
        self.assertEqual([counts[k] for k in ("plus_1_L","invalid","EMPTY")],[1,1,1])
