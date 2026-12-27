import unittest
from timing_audit import quote_gaps, stats


class Timing(unittest.TestCase):
    def test_boundaries(self):
        d = dict(opened=0,closed=900,quotes=[[i] for i in range(5,898)
                                            if i not in (300,449,459)])
        self.assertEqual(quote_gaps(d),[("BEFORE",0,5),("BEFORE",299,301),
                                       ("BEFORE",448,450),("ENTRY",458,460),
                                       ("LAST10",897,900)])

    def test_missing(self):
        self.assertEqual(quote_gaps(dict(opened=0,closed=900,quotes=[])),[("ENTRY",0,900)])
        self.assertEqual(stats([]),"n/a")
