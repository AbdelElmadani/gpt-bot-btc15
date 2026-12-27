import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import recorder as r


class Record(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.feed = Mock()
        self.db = self.feed.CALM = self.feed.SIGNALS = self.dir/"db"
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE market_targets(ticker,target,opened,closed);
            INSERT INTO market_targets VALUES('test',50000,900,1800);
            CREATE TABLE raw_prices(ts,price);
            INSERT INTO raw_prices VALUES(899,9),(900,10),(1799,11),(1800,12);
            CREATE TABLE signals(published,signal,cb_move,lead,cb_age_ms,brti_age_ms,cb_price,brti_price,brti_move);
            CREATE TABLE decisions(published,status,target,ticker,version);
            INSERT INTO decisions VALUES(910,'GREEN',50000,'test','market-calm-15m-v4');
            CREATE TABLE markets(ticker,closes,version,events,result);
            INSERT INTO markets VALUES('test',1800,'123','{}','yes');
        """)

    def test_cutoff(self):
        d = r.complete(r.sources(self.feed,900,self.db),[],self.feed)
        self.assertEqual(d["prices"],[(900,10),(1799,11)])
        self.assertEqual(d["result"],"yes")
        self.assertIn("signals_gap",d["issues"])
        self.feed.result.assert_not_called()

    def test_missing(self):
        self.assertIn("market_missing_or_ambiguous",r.sources(self.feed,0,self.db)["issues"])

    def test_no_result(self):
        d = r.sources(self.feed,900,self.db)
        del d["result"]
        self.feed.result.return_value = None
        self.assertIn("pending_result",r.complete(d,[],self.feed)["issues"])

    def test_quota(self):
        with patch("recorder.shutil.disk_usage",return_value=Mock(free=1024)):
            with self.assertRaises(SystemExit):
                r.write(self.dir/"small",b"1")

    @patch("recorder.shutil.disk_usage",return_value=Mock(free=10**10))
    def test_one_day(self,disk):
        with patch.object(r,"OUT",self.dir),patch.object(r,"check"),patch.object(r,"sources") as src, \
             patch.object(r.time,"time",side_effect=[899]+[900+i*900+930 for i in range(96)]), \
             patch.object(r.time,"sleep"),redirect_stdout(io.StringIO()):
            self.feed.market.return_value = None
            src.side_effect=lambda feed,t:dict(opened=t,closed=t+900,issues=["missing"])
            r.run(self.feed,None)
            self.assertEqual(src.call_count,96)
            r.run(self.feed,None)
            self.assertEqual(src.call_count,96)
            manifest = json.loads((self.dir/"manifest.json").read_text())
            self.assertEqual(manifest["slots"][-1]["file"],"86400.json.gz")
            with self.assertRaises(FileExistsError):
                r.archive(self.dir,dict(opened=900))
            (self.dir/"900.json.gz").unlink()
            with self.assertRaises(ValueError):
                r.index(self.dir)
