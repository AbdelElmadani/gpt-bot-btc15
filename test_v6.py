import io
import sqlite3
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import study
import test_study
import v5
import v6


class V6(unittest.TestCase):
    step = test_study.Study.step

    def setUp(self):
        test_study.Study.setUp(self)
        self.db.execute("""CREATE TABLE signals(published,signal,cb_move,lead,
                         cb_age_ms,brti_age_ms,brti_price)""")
        self.feed.SIGNALS = self.db
        self.feed.read = lambda db, sql, args: db.execute(sql,args).fetchall()
        self.step(790)
        self.samples = self.feed.signals(790,795)
        self.feed.signals = lambda start,at: self.samples

    def run_case(self, price=10055, age=2, source_age=100, prior=10055,
                 duplicate=False, missing=False, final=None):
        self.samples[-1] = (795,"NEUTRAL",0,0,5,source_age)
        if not missing:
            for i in range(1 + int(duplicate)):
                self.db.execute("INSERT INTO signals VALUES (?,?,?,?,?,?,?)",
                                (*self.samples[-1],price))
        self.feed.prices = lambda at,n: [(at-age-i,prior) for i in range(n,-1,-1)]
        if final:
            self.feed.quote = lambda *a: dict(received=final,yes_ask=.97,no_ask=.96)
        with patch.object(self.feed,"get",wraps=self.feed.get) as book:
            event = self.step(795)["v1"]
            self.assertEqual(book.call_count,1)
        if age>1.5:
            self.assertEqual(event["plans"][v5.PLAN],"UNKNOWN_DATA")
            self.assertEqual(event["plans"]["route_calm_both"],"UNKNOWN_DATA")
        return event

    def action(self, **kw):
        return self.run_case(**kw)["plans"][v6.PLAN]

    def test_one_book_and_separate_settlement(self):
        self.feed.status="RED"
        self.samples[2]=(790.2,"DOWN_WARNING",-8,-18,5,5)
        e=self.run_case(price=10050.5)
        self.assertEqual(e["plans"][v6.PLAN],"PAPER_BUY")
        self.assertEqual(e["final"]["price"],10055)
        self.assertEqual(e["v6_fallback"]["s5"]["status"],"WARNING")
        self.assertNotIn("v5_zone", e)
        with redirect_stdout(io.StringIO()) as output:
            study.settle(self.db,self.feed,910)
            study.report(self.db)
        log=output.getvalue()
        self.assertIn("V5 PAPER CLEAN {'UNKNOWN_DATA': 1}",log)
        self.assertIn("V6 PAPER CLEAN {'LOSS': 1}",log)
        self.assertIn("V6 FALLBACK CLEAN {'LOSS': 1}",log)

    def test_fresh_no_lookup(self):
        with patch.object(self.feed,"read",side_effect=AssertionError) as read:
            event=self.run_case(age=1.5)
            read.assert_not_called()
        self.assertNotIn("v6_fallback",event)
        self.assertEqual(event["plans"][v6.PLAN],event["plans"][v5.PLAN])

    def test_quote_before_start(self):
        self.assertEqual(self.action(final=789),"UNKNOWN_QUOTE")

    def test_future_observation(self):
        self.samples[0]=(796,"NEUTRAL",0,0,5,5)
        self.assertEqual(self.action(),"UNKNOWN_S5")

    def test_reversal(self):
        self.assertEqual(self.action(price=9940),"RECHECK")

    def test_low(self):
        self.assertEqual(self.action(price=10049),"RECHECK")

    def test_thin(self):
        self.feed.depth=1
        self.assertEqual(self.action(),"NO_FULL_BOOK")

    def test_orange(self):
        self.assertEqual(self.action(prior=10015),"ORANGE")

    def test_missing_calm(self):
        self.feed.status="UNKNOWN"
        self.assertEqual(self.action(),"UNKNOWN_CALM")

    def test_gap_in_orange(self):
        self.assertEqual(self.action(age=2.4),"UNKNOWN_ORANGE")

    def test_duplicate(self):
        self.assertEqual(self.action(duplicate=True),"UNKNOWN_S5_ROW")

    def test_no_row(self):
        self.assertEqual(self.action(missing=True),"UNKNOWN_S5_ROW")

    def test_missing_price(self):
        self.assertEqual(self.action(price=None),"INVALID_S5_PRICE")

    def test_negative_age(self):
        self.assertEqual(self.action(source_age=-1),"INVALID_S5_PRICE")

    def test_invalid_age(self):
        self.assertEqual(self.action(source_age=1200),"UNKNOWN_S5")

    def test_database_error_isolated(self):
        with patch.object(self.feed,"read",side_effect=sqlite3.OperationalError):
            self.assertEqual(self.action(),"UNKNOWN_V6_OperationalError")

    def test_review_deadline(self):
        original=v6.fallback
        def slow(*args):
            return original(*args[:6],lambda:795.36,*args[7:])
        with patch.object(v6,"fallback",side_effect=slow):
            self.assertEqual(self.action(),"LATE")

    def test_no_retroactive_reports(self):
        with redirect_stdout(io.StringIO()) as out:
            v6.report([("old",{"v1":{"plans":{v5.PLAN:"ORANGE"}}},"unused")],study.pnl)
        self.assertEqual(out.getvalue(),"")

    def test_preflight(self):
        self.run_case()
        with redirect_stdout(io.StringIO()):
            v6.preflight(self.feed,self.samples[-1])
        self.db.execute("UPDATE signals SET brti_price=NULL")
        with self.assertRaises(SystemExit):
            v6.preflight(self.feed,self.samples[-1])
