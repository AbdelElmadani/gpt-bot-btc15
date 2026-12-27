from collections import Counter, defaultdict
import unittest
from archive_audit import compare, gaps
from score import evaluate


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.c, self.v = Counter(), defaultdict(list)
        self.d = dict(opened=0,closed=900,target=10000,prices=[[799,10051]],
                      signals=[[799.2,"NEUTRAL",0,0,0,200,9999,10051,0]],
                      events={"v1":dict(at=800,final=evaluate("v1",10051,10000,100))})

    def test_offline_only(self):
        self.d["signals"].append([800.01,"NEUTRAL",0,0,0,10,0,9999,0])
        compare(self.d,self.c,self.v)
        self.assertEqual(self.c["same_cent"],1)
        self.assertEqual(self.c["at_no_valid_s5_price"],1)

    def test_latest_bad(self):
        for age in (50,None):
            self.d["signals"].append([799.95,"NEUTRAL",0,0,0,age,0,10000,0])
        compare(self.d,self.c,self.v)
        self.assertEqual(self.c["at_no_valid_s5_price"],1)

    def test_score_flip(self):
        self.d["signals"].append([799.9,"NEUTRAL",0,0,0,50,0,9999,0])
        compare(self.d,self.c,self.v)
        self.assertEqual(self.c["at_eligibility_changed"],1)
        self.assertEqual(self.c["at_side_changed"],1)

    def test_gaps(self):
        self.d["calm"]=[[i] for i in range(12,900)]
        self.assertEqual(gaps(self.d,"calm",3),{"BEFORE"})
        del self.d["calm"][436:442]
        self.assertEqual(gaps(self.d,"calm",3),{"BEFORE","ENTRY"})
