import unittest
import io
from contextlib import redirect_stdout
from zone import inspect_zone, window, VARIANTS
from zone_replay import extract
from gates import decisions
from score import PROFILES
from study import zone_report


class ZoneTests(unittest.TestCase):
    def setUp(self):
        self.rows = [(i, 10050) for i in range(901)]

    def flags(self, left=120):
        return inspect_zone(self.rows, 10000, left, 900, left)["flags"]

    def test_deep_hits_symmetric(self):
        for price in (10020, 9980, 10000):
            self.rows[600] = (600, price)
            self.assertTrue(all(self.flags().values()))

    def test_isolated_edge(self):
        self.rows[600] = (600, 10022)
        self.assertEqual(self.flags(), dict(orange=True, edge_pair=False,
                                            route_window=True, route_pair=False))
        self.rows[600] = (600, 10022.01)
        self.assertFalse(any(self.flags().values()))

    def test_two_consecutive(self):
        self.rows[493:495] = [(493, 10021.01), (494, 10021.93)]
        self.assertTrue(all(self.flags().values()))

    def test_crossing(self):
        self.rows[600] = (600, 9979)
        self.assertTrue(self.flags()["edge_pair"])

    def test_current_hit(self):
        self.rows[900] = (900, 10021.77)
        self.assertTrue(self.flags()["route_pair"])

    def test_ambiguous_gap(self):
        self.rows[600] = (600, 10021)
        self.rows.pop(599)
        self.assertTrue(self.flags()["edge_pair"])
        self.rows.pop(598)
        self.assertEqual(self.flags(), dict.fromkeys(VARIANTS))

    def test_routing_boundary(self):
        self.rows[510] = (510, 10001)
        self.assertTrue(all(self.flags(145).values()))
        self.assertEqual(self.flags(145.01), dict(orange=True, edge_pair=True,
                                                  route_window=False, route_pair=False))

    def test_before_opening_buffer_and_future(self):
        self.rows[539] = (539, 10001)
        self.rows.append((901, 10001))
        self.assertFalse(any(self.flags(450).values()))
        self.rows[540] = (540, 10022)
        self.assertTrue(all(self.flags(450).values()))

    def test_reference_missing(self):
        self.rows = self.rows[540:]
        self.assertEqual(self.flags(180), dict.fromkeys(VARIANTS))

    def test_warning_has_priority_over_released_entry(self):
        self.rows[600] = (600, 10021)
        e = dict(nearest=21, zone=dict(flags=self.flags()), s5="WARNING",
                 calm=["GREEN", "GREEN"])
        self.assertEqual(decisions(e)["edge_pair"], "WARNING")
        self.assertNotIn("PAPER_BUY", decisions(e).values())

    def test_entry_price_and_time(self):
        t = dict(health=dict(snapshotBasis="PRE_ENTRY", preEntryComparable=True,
                             capturedAtIso="t", marketTicker="k", targetPrice=10000,
                             rawSamples=self.rows),
                 entry_timestamp="t", entry_seconds=120, entry_btc_price=10022,
                 stake=100, pnl=-100, market_ticker="k", target_price=10000,
                 decision_price_source="KALSHI_CF_BRTI", result="LOSS")
        flags = extract(t)[2]
        self.assertTrue(all(flags[k] for k in VARIANTS))
        self.assertFalse(flags["21/420"])
        t["entry_seconds"] = 10
        self.assertEqual(extract(t),"time")

    def test_paired_losses_and_pending(self):
        plans = dict.fromkeys(VARIANTS,"ORANGE")
        plans["edge_pair"] = "PAPER_BUY"
        ev = dict.fromkeys(PROFILES, dict(first=dict(side="UP"), ask=.97, plans=plans))
        with redirect_stdout(io.StringIO()) as output:
            zone_report([("a", ev, "no"), ("b",ev,None), ("c",ev,"yes")])
        self.assertIn("v1 2 edge_pair 1 1 -96.91 -96.91 1 1",output.getvalue())
