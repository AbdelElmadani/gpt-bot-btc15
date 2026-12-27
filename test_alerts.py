import io
import json
import sqlite3
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import alerts
import test_study


class Alerts(unittest.TestCase):
    def setUp(self):
        c = test_study.Study()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.db = c.db
        self.out = sqlite3.connect(":memory:")
        self.addCleanup(self.out.close)
        alerts.setup(self.out,780)
        c.step(790)
        self.e = c.step(795)["v1"]

    def messages(self,now):
        alerts.scan(self.db,self.out,now)
        return dict(self.out.execute("SELECT id,body FROM queue"))

    def test_buy_win_once(self):
        msg = self.messages(796)
        self.assertIn("🤖 GPT BTC15\n🟢 PAPER BUY",msg["test/buy"])
        self.assertEqual(msg,self.messages(900))
        self.db.execute("UPDATE markets SET result='yes'")
        alerts.setup(self.out,901)
        end = self.messages(905)
        self.assertIn("WIN | PAPER +3.09",end["test/final"])
        self.assertEqual(len(self.messages(910)),3)

    def test_loss_and_expired_buy(self):
        self.db.execute("UPDATE markets SET result='no'")
        msg = self.messages(930)
        self.assertNotIn("test/buy",msg)
        self.assertIn("LOSS | PAPER -100.00",msg["test/final"])

    def test_skip(self):
        self.e["plans"]["route_calm_both"] = "CALM"
        self.db.execute("UPDATE markets SET events=?",(json.dumps({"v1":self.e}),))
        self.assertEqual(list(self.messages(799)),["start"])
        self.assertIn("NO TRADE | PAPER\nReason CALM",self.messages(901)["test/final"])

    def test_previous_market(self):
        self.out.execute("UPDATE progress SET start=901")
        self.assertEqual(list(self.messages(902)),["start"])

    def test_config(self):
        p = Mock()
        p.read_text.return_value = 'TELEGRAM_BOT_TOKEN="123:abc"\nTELEGRAM_CHAT_ID=-123'
        self.assertEqual(alerts.credentials(p),("123:abc","-123"))
        p.read_text.return_value += "\nTELEGRAM_ENABLED=false"
        with self.assertRaises(SystemExit):
            alerts.credentials(p)

    @patch("alerts.build_opener")
    def test_timeout(self,opener):
        send = opener.return_value.open
        send.side_effect = TimeoutError("secret")
        with redirect_stdout(io.StringIO()) as log:
            for t in (800,850):
                alerts.deliver(self.out,("secret","1"),t)
        self.assertNotIn("secret",log.getvalue())
        self.assertIn("uncertain",log.getvalue())
        send.assert_called_once()

    @patch("alerts.build_opener")
    def test_rate_limit(self,opener):
        send = opener.return_value.open
        send.side_effect = HTTPError("url",429,"slow",{},io.BytesIO(b'{"parameters":{"retry_after":23}}'))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(alerts.deliver(self.out,("token","1"),800),23)
            send.side_effect = None
            send.return_value.__enter__.return_value = io.BytesIO(b'{"ok":true}')
            alerts.deliver(self.out,("token","1"),825)
        self.assertEqual(self.out.execute("SELECT status FROM queue").fetchone()[0],"sent")
