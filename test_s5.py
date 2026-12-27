import io
import unittest
from contextlib import redirect_stdout

import test_study
from gates import inspect_s5
from study import paired_s5, settle, report


def signal(start, at):
    rows = test_study.Feed().signals(start, at)
    rows[20] = (start+2, "DOWN_WARNING", -5, -10, 10, 10)
    return rows


class Protection(unittest.TestCase):
    def test_early_warning_survives_neutral_end(self):
        data = inspect_s5(signal(0,5),0,5,"UP")
        self.assertEqual((data["status"],data["hits"],data["first_s"]),("WARNING",1,2))

    def test_symmetric(self):
        rows = signal(0,5)
        rows[20] = (2,"UP_WARNING",5,10,0,0)
        self.assertEqual(inspect_s5(rows,0,5,"DOWN")["status"],"WARNING")
        self.assertEqual(inspect_s5(rows,0,5,"UP")["status"],"PASS")

    def test_both_required(self):
        for move,lead in [(-4,-10),(-5,-9)]:
            rows = signal(0,5)
            rows[20] = (2,"DOWN_WARNING",move,lead,0,0)
            self.assertEqual(inspect_s5(rows,0,5,"UP")["status"],"PASS")

    def test_invalid_not_released(self):
        rows = signal(0,5)
        for bad in [rows[:-4], rows[1:]+[(5.1,"NEUTRAL",0,0,0,0)],
                    rows[:-1]+[(5,"NEUTRAL",0,0,751,0)],rows[:20],rows+rows]:
            self.assertEqual(inspect_s5(bad,0,5,"UP")["status"],"UNKNOWN_S5")


class Pair(unittest.TestCase):
    def setUp(self):
        self.c = test_study.Study()
        self.c.setUp()
        self.addCleanup(self.c.doCleanups)
        self.c.feed.signals = signal
        self.c.step(790)

    def test_warning_only(self):
        c = self.c
        e = c.step(795)["v1"]
        self.assertTrue(paired_s5(e))
        self.assertEqual(e["plans"]["route_calm_both"],"WARNING")
        with redirect_stdout(io.StringIO()) as buf:
            settle(c.db,c.feed,904)
            report(c.db)
        self.assertIn("saved_L 1 missed_W 0 with 0 without -100",buf.getvalue())
        self.assertIn("warning_delta 100",buf.getvalue())

    def test_win_cost(self):
        c = self.c
        c.step(795)
        c.feed.result = lambda k: "yes"
        with redirect_stdout(io.StringIO()) as buf:
            settle(c.db,c.feed,904)
            report(c.db)
        self.assertIn("saved_L 0 missed_W 1",buf.getvalue())
        self.assertIn("warning_delta -3.09",buf.getvalue())

    def test_calm_overlap(self):
        self.c.feed.status = "RED"
        self.assertFalse(paired_s5(self.c.step(795)["v1"]))

    def test_depth_overlap(self):
        self.c.feed.depth = 2
        self.assertFalse(paired_s5(self.c.step(795)["v1"]))

    def test_zone_overlap(self):
        orig = self.c.feed.prices
        def tape(at,n):
            rows = orig(at,n)
            if len(rows) >= 30:
                rows[-30] = (at-29,10001)
            return rows
        self.c.feed.prices = tape
        e = self.c.step(795)["v1"]
        self.assertEqual(e["without_warning"],"ORANGE")
        self.assertFalse(paired_s5(e))
