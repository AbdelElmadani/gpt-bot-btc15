import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
import test_study
from alerts import notice
from study import report, settle


class Recovery(unittest.TestCase):
    def setUp(self):
        self.c = test_study.Study()
        self.c.setUp()
        self.addCleanup(self.c.doCleanups)
        self.log = redirect_stdout(io.StringIO())
        self.log.__enter__()
        self.addCleanup(self.log.__exit__,None,None,None)

    def miss(self,t):
        with patch.object(self.c.feed,"quote",side_effect=ValueError("private")):
            return self.c.step(t)["v1"]

    def test_isolated(self):
        for t in (500,510,520,530):
            self.assertEqual(self.miss(t)["consecutive"],1)
            self.assertEqual(self.c.step(t+1)["v1"]["consecutive"],0)
        self.c.step(790)
        e=self.c.step(795)["v1"]
        self.assertEqual(e["misses"],4)
        self.assertIn("PAPER BUY",notice(e,"test",900,None,796)[1])
        settle(self.c.db,self.c.feed,904)
        with redirect_stdout(io.StringIO()) as buf:
            report(self.c.db)
        self.assertIn("GAPS separate v1 route_calm_both {'LOSS': 1}",buf.getvalue())

    def test_persistent(self):
        for i in range(4):
            e=self.miss(790+i*.25)
        self.assertEqual(self.c.step(795)["v1"]["stop"],"UNKNOWN_FEED")
        msg=notice(e,"test",900,"unused",901)[1]
        self.assertIn("Reason UNKNOWN_FEED",msg)
        self.assertIn("QUOTE_ValueError",msg)
        self.assertNotIn("private",msg)

    def test_stale_then_warning(self):
        with patch.object(self.c.feed,"prices",return_value=[(786,10055)]):
            e=self.c.step(789)["v1"]
        self.assertEqual(e["issue"],"BRTI_AGE_ValueError")
        self.assertNotIn("start",e)
        self.c.step(790)
        with patch.object(self.c.feed,"signals",return_value=[]):
            e=self.c.step(795)["v1"]
        self.assertEqual(e["plans"]["route_calm_both"],"UNKNOWN_S5")
        self.assertEqual(self.c.step(800)["v1"],e)
