from unittest import TestCase
from unittest.mock import Mock, patch
from feed_audit import gaps, probe


class FeedAudit(TestCase):
    def test_intervals(self):
        self.assertEqual(gaps([(9,), (10,), (12,), (13,)],10,15), [(11.5,12),(14.5,15)])
        self.assertEqual(gaps([(9,), (10,), (11,)],10,12), [])

    @patch("feed_audit.time.time",return_value=100)
    def test_separate_sources(self,clock):
        feed = Mock()
        feed.quote.side_effect = ValueError("sensitive")
        self.assertEqual(probe(feed,None),"quote_ValueError")
        feed.quote.side_effect = None
        feed.prices.side_effect = ValueError()
        self.assertEqual(probe(feed,None),"BRTI_ValueError")
        feed.prices.side_effect = None
        feed.prices.return_value = [(98,50000)]
        self.assertEqual(probe(feed,None),"BRTI_age_over_1.5s")
        feed.prices.return_value = [(99,50000)]
        self.assertEqual(probe(feed,None),"OK")
        feed.get.assert_not_called()
