import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import daily as d


class Daily(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for cm in (patch.object(d, "ROOT", self.root),
                   patch("daily.shutil.disk_usage",return_value=Mock(free=10**10)),
                   redirect_stdout(io.StringIO())):
            cm.__enter__()
            self.addCleanup(cm.__exit__,None,None,None)
        self.state = d.current(1798480456)
        self.start = self.state["start"]

    def build(self):
        t = self.state["start"]
        folder = d.prepare(t)
        for i in range(d.r.N):
            a = t+i*d.r.SLOT
            d.r.archive(folder,dict(opened=a,closed=a+d.r.SLOT,ticker=str(i),
                                    issues=["quotes_gap"] if not i else []))
        return folder

    def test_separate_days(self):
        for i in range(2):
            folder = self.build()
            d.seal(self.state)
            self.assertFalse(folder.exists())
            start = self.start+i*86400
            archive = self.root/(d.name(start)+".zip")
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(len(z.namelist()),98)
                meta = json.loads(z.read("manifest.json"))
                self.assertEqual(meta["sample"]["start"],start)
                self.assertEqual(len(meta["slots"]),96)
                self.assertEqual(meta["slots"][0]["issues"],["quotes_gap"])
                self.assertEqual(meta["slots"][-1]["file"],str(start+95*900)+".json.gz")
            self.assertEqual(self.state["sealed"][-1]["sha256"],d.digest(archive))
        self.assertEqual(self.state["start"],self.start+172800)

    def test_retention_scope(self):
        original = self.root/"benchmark-96-original"
        original.mkdir()
        other = self.root/"BTC15-2000-01-01_0000Z.zip"
        other.write_bytes(b"other")
        for _ in range(8):
            self.build()
            d.seal(self.state)
        self.assertTrue(original.is_dir())
        self.assertEqual(other.read_bytes(),b"other")
        self.assertFalse((self.root/(d.name(self.start)+".zip")).exists())
        self.assertEqual(len(self.state["sealed"]),7)
        self.assertEqual(len(list(self.root.glob("*.zip"))),8)

    def test_partial_restart(self):
        folder = d.prepare(self.start)
        d.r.archive(folder,dict(opened=self.start,closed=self.start+900,issues=[]))
        with self.assertRaises(ValueError):
            d.seal(self.state)
        self.assertEqual(d.current(self.start+20000),self.state)
        self.assertEqual(len(list(folder.glob("*.json.gz"))),1)

    def test_changed_archive_never_overwritten(self):
        folder = self.build()
        p = self.root/(d.name(self.start)+".zip")
        p.write_bytes(b"broken")
        with self.assertRaises(zipfile.BadZipFile):
            d.seal(self.state)
        self.assertEqual(p.read_bytes(),b"broken")
        self.assertTrue(folder.exists())
        self.assertEqual(self.state["sealed"],[])

    def test_rename_before_state_recovery(self):
        self.build()
        with patch("daily.save",side_effect=OSError("crash")):
            with self.assertRaises(OSError):
                d.seal(self.state)
        self.state = d.current(self.start+100000)
        d.seal(self.state)
        self.assertEqual(len(self.state["sealed"]),1)
        self.assertEqual(len(list(self.root.glob("*.zip"))),1)

    def test_reserve(self):
        folder = self.build()
        d.r.index(folder,seal=True)
        with patch("daily.shutil.disk_usage",return_value=Mock(free=d.RESERVE)):
            with self.assertRaises(RuntimeError):
                d.seal(self.state)
        self.assertTrue(folder.exists())
        self.assertFalse(list(self.root.glob("*.zip")))

    def test_missing_quotes_flagged(self):
        folder = d.prepare(self.start)
        data = dict(opened=self.start,closed=self.start+900,issues=[])
        with patch("recorder.sources",return_value=data):
            d.finish(self.state,None,self.start,[],None)
        self.assertIn("no_live_quotes",data["issues"])
        self.assertEqual(len(list(folder.glob("*.json.gz"))),1)

    def test_resume_and_first_new_slot(self):
        # An interrupted day needs exactly one more slot. Capture the new day
        # before the old one finishes writing, and preserve the next open.
        folder = self.build()
        last = self.start+95*900
        (folder/f"{last}.json.gz").unlink()
        now = last+930
        feed = Mock()
        feed.market.return_value = dict(opened=last+900,close=last+1800,
                                        ticker="next",target=55000)
        data = dict(opened=last,closed=last+900,issues=[])
        with patch("daily.time.time",return_value=now),patch("daily.time.sleep",side_effect=KeyboardInterrupt), \
             patch("recorder.observe") as sample,patch("recorder.sources",return_value=data) as source:
            with self.assertRaises(KeyboardInterrupt):
                d.run(feed,None)
            sample.assert_called_once()
            source.assert_called_once_with(feed,last)
        self.assertEqual(d.current(now)["start"],last+900)
