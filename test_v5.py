import io
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from unittest.mock import patch

import study
import test_study
import v5


class Forward(unittest.TestCase):
    setUp = test_study.Study.setUp
    step = test_study.Study.step

    def result_at(self, price, end=795):
        self.step(790)
        self.feed.price = price
        return self.step(end)["v1"]["plans"]

    def test_warning_red_and_relaxed_score(self):
        self.feed.status = "RED"
        signals = self.feed.signals(790,795)
        signals[1] = (790.1,"DOWN_WARNING",-9,-20,0,0)
        with patch.object(self.feed,"signals",return_value=signals), patch.object(
                self.feed,"get",wraps=self.feed.get) as book:
            plans = self.result_at(10050.5)
        self.assertEqual(book.call_count,1)
        self.assertEqual(plans["route_calm_both"],"RECHECK")
        self.assertEqual(plans[v5.PLAN],"PAPER_BUY")
        study.settle(self.db,self.feed,904)
        with redirect_stdout(io.StringIO()) as out:
            study.report(self.db)
        self.assertIn("V5 PAPER CLEAN {'LOSS': 1}",out.getvalue())

    def test_low_score(self):
        self.assertEqual(self.result_at(10050)[v5.PLAN],"RECHECK")

    def test_changed_side(self):
        self.assertEqual(self.result_at(9940)[v5.PLAN],"RECHECK")

    def test_unknown_calm(self):
        self.feed.status = "UNKNOWN"
        self.assertEqual(self.result_at(10055)[v5.PLAN],"UNKNOWN_CALM")

    def test_unknown_s5(self):
        with patch.object(self.feed,"signals",return_value=[]):
            self.assertEqual(self.result_at(10055)[v5.PLAN],"UNKNOWN_S5")

    def test_thin(self):
        self.feed.depth = 1
        self.assertNotEqual(self.result_at(10055)[v5.PLAN],"PAPER_BUY")

    def test_late(self):
        self.assertEqual(self.result_at(10055,797)[v5.PLAN],"LATE")

    def test_shorter_window(self):
        rows = [(i,10001 if i==450 else 10055) for i in range(373,796)]
        with patch.object(self.feed,"prices",side_effect=lambda at,n: [r for r in rows if r[0]<=at]):
            plans = self.result_at(10055)
        self.assertEqual(plans["route_calm_both"],"ORANGE")
        self.assertEqual(plans[v5.PLAN],"PAPER_BUY")

    def test_recent_orange(self):
        rows = [(i,10001 if i==550 else 10055) for i in range(373,796)]
        with patch.object(self.feed,"prices",side_effect=lambda at,n: [r for r in rows if r[0]<=at]):
            self.assertEqual(self.result_at(10055)[v5.PLAN],"ORANGE")

    def test_budget(self):
        for i in range(500,1000):
            p = Decimal(i)/1000
            qty, debit, fee = v5.position(p)
            self.assertLessEqual(debit,100)
            self.assertEqual(debit,qty*p+fee)
            self.assertGreater((qty+1)*p*(1+Decimal(".07")*(1-p)),100)
