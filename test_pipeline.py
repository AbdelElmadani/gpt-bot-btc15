"""Five checks together with independent market and signal clocks."""
from contextlib import redirect_stdout
import io
import json
import sqlite3
import unittest
from unittest.mock import patch

import test_study
from study import doctor, init, report, settle, tick


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        init(self.db)
        self.m = dict(ticker="fixture", opened=0, close=900, target=10000)
        self.f = test_study.Feed()
        self.f.price = 10100
        self.f.market = lambda now:self.m
        self.f.now = 790
        # Use the same signal timestamp and fields that doctor() reads from Feed.
        self.db.execute("""CREATE TABLE signals(published,signal,cb_move,lead,
                         cb_age_ms,brti_age_ms,brti_price)""")
        last = self.f.signals(self.f.now - 5, self.f.now)[-1]
        self.db.execute("INSERT INTO signals VALUES(?,?,?,?,?,?,?)", (*last, self.f.price))
        self.f.SIGNALS = self.db
        self.f.read = lambda db, sql, args: db.execute(sql, args).fetchall()

    def step(self, now):
        self.f.now = now
        tick(self.db, self.f, None, self.m, 0, "test", lambda:now)
        return json.loads(self.db.execute("SELECT events FROM markets").fetchone()[0])

    def test_both_directions(self):
        for spot, outcome in ((10100,"yes"),(9900,"no")):
            self.db.execute("DELETE FROM markets")
            self.f.price = spot
            self.step(790)
            with patch.object(self.f,"get",wraps=self.f.get) as read:
                entries = self.step(795)
                self.assertEqual(entries,self.step(796))
                read.assert_called_once()
            for e in entries.values():
                self.assertEqual(e["plans"]["route_calm_both"],"PAPER_BUY")
                self.assertEqual(e["s5"],"PASS")
                self.assertEqual(e["depth_control"],"PASS")
            with patch.object(self.f,"result",side_effect=[None,outcome]) as get:
                with redirect_stdout(io.StringIO()) as buf:
                    settle(self.db,self.f,904)
                    settle(self.db,self.f,920)
                    report(self.db)
                    settle(self.db,self.f,995)
                    settle(self.db,self.f,1100)
                    report(self.db)
                self.assertEqual(get.call_count,2)
                self.assertIn("route_calm_both {'PENDING': 1}",buf.getvalue())
                self.assertIn("route_calm_both {'WIN': 1}",buf.getvalue())

    def test_calm_compatibility(self):
        self.db.execute("CREATE TABLE decisions(published,ticker,target,status,version)")
        self.db.execute("INSERT INTO decisions VALUES(790,'fixture',10000,'GREEN','market-calm-15m-v4')")
        self.f.CALM = None
        self.f.read = lambda path,sql,args:self.db.execute(sql,args).fetchall()
        e = self.step(790)["v1"]
        self.assertEqual(e["initial_calm"],"GREEN")
        self.assertTrue(e["initial_v4"]["missing_detail"])
        e = self.step(795)["v1"]
        self.assertEqual(e["plans"]["route_calm_both"],"UNKNOWN_CALM")

    def check(self):
        with patch("study.time.time",return_value=790), redirect_stdout(io.StringIO()):
            doctor(self.f,None,"fixture")

    def test_red_is_valid_feed_but_blocks(self):
        self.f.status = "RED"
        self.check()
        self.step(790)
        e = self.step(795)["v1"]
        self.assertEqual(e["plans"]["route_calm_both"],"CALM")

    def test_unknown_calm_fails_check(self):
        self.f.status = "UNKNOWN"
        with self.assertRaisesRegex(SystemExit,"Market Calm"):
            self.check()

    def test_s5_outage(self):
        self.f.signals = lambda a,b:[]
        with self.assertRaisesRegex(SystemExit,"S5"):
            self.check()
        self.step(790)
        self.assertEqual(self.step(795)["v1"]["plans"]["route_calm_both"],"UNKNOWN_S5")

    def test_missing_s5_price_row_blocks_startup(self):
        self.db.execute("DELETE FROM signals")
        with self.assertRaisesRegex(SystemExit, "V6 S5 row missing or ambiguous"):
            self.check()

    def test_empty_book(self):
        self.f.get = lambda *a,**kw:{"orderbook":{"yes":[],"no":[]}}
        with self.assertRaisesRegex(SystemExit,"No book"):
            self.check()

    def test_unknown_settlement(self):
        self.step(790)
        self.step(795)
        self.f.result = lambda key:"unused"
        settle(self.db,self.f,905)
        self.assertIsNone(self.db.execute("SELECT result FROM markets").fetchone()[0])
