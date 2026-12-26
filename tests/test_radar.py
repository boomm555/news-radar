"""Unit tests for scripts/radar.py pure logic. No network access."""
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

SPEC = importlib.util.spec_from_file_location(
    "radar", Path(__file__).resolve().parents[1] / "scripts" / "radar.py")
radar = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(radar)
UTC = timezone.utc


class CanonicalTests(unittest.TestCase):
    def test_strips_tracking_params_and_fragment(self):
        self.assertEqual(
            radar.canonical("https://Example.COM/a?utm_source=x&id=1#section"),
            "https://example.com/a?id=1")

    def test_same_article_different_anchor_deduplicates(self):
        self.assertEqual(
            radar.canonical("https://example.com/a#top"),
            radar.canonical("https://example.com/a#comments"))

    def test_query_order_and_default_port_normalized(self):
        self.assertEqual(
            radar.canonical("https://example.com:443/a?b=2&a=1"),
            radar.canonical("https://example.com/a?a=1&b=2"))

    def test_non_default_port_kept(self):
        self.assertEqual(radar.canonical("http://example.com:8080/a"),
                         "http://example.com:8080/a")

    def test_rejects_credentials_and_bad_schemes(self):
        self.assertEqual(radar.canonical("https://user:pw@example.com/a"), "")
        self.assertEqual(radar.canonical("javascript:alert(1)"), "")
        self.assertEqual(radar.canonical("not a url"), "")


class StampTests(unittest.TestCase):
    def test_iso_with_z(self):
        self.assertEqual(radar.stamp("2026-12-25T15:00:00+08:00"),
                         datetime(2026, 12, 25, 7, 0, tzinfo=UTC))
        self.assertEqual(radar.stamp("2026-12-25T07:00:00Z"),
                         datetime(2026, 12, 25, 7, 0, tzinfo=UTC))

    def test_rfc822(self):
        self.assertEqual(radar.stamp("Thu, 25 Dec 2026 07:00:00 GMT"),
                         datetime(2026, 12, 25, 7, 0, tzinfo=UTC))

    def test_naive_and_garbage_are_unknown(self):
        self.assertIsNone(radar.stamp("2026-12-25 07:00:00"))
        self.assertIsNone(radar.stamp("yesterday"))


RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<item><title>  Inside   window </title><link>https://example.com/1?utm_medium=rss</link>
<pubDate>Thu, 25 Dec 2026 06:00:00 GMT</pubDate></item>
<item><title>Too old</title><link>https://example.com/2</link>
<pubDate>Mon, 22 Dec 2026 06:00:00 GMT</pubDate></item>
<item><title>From the future</title><link>https://example.com/3</link>
<pubDate>Fri, 26 Dec 2026 06:00:00 GMT</pubDate></item>
<item><title>No time</title><link>https://example.com/4</link></item>
<item><title></title><link>https://example.com/5</link>
<pubDate>Thu, 25 Dec 2026 06:00:00 GMT</pubDate></item>
</channel></rss>"""


class InspectFeedTests(unittest.TestCase):
    def test_time_window_filtering_and_counts(self):
        end = datetime(2026, 12, 25, 7, 0, tzinfo=UTC)
        start = end - timedelta(hours=24)
        report, records = radar.inspect_feed(
            ("tech", "Example", "https://example.com/feed"), start, end,
            getter=lambda url: RSS)
        self.assertEqual(report["status"], "ok")
        self.assertEqual((report["seen"], report["usable"], report["old"],
                          report["future"], report["unknown"], report["invalid"]),
                         (5, 1, 1, 1, 1, 1))
        self.assertEqual(records[0]["url"], "https://example.com/1")
        self.assertEqual(records[0]["title"], "Inside window")

    def test_dtd_rejected(self):
        payload = b'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY x "y">]><rss></rss>'
        with self.assertRaises(ValueError):
            list(radar.entries(payload, "https://example.com/"))


class MergeTests(unittest.TestCase):
    def test_duplicate_url_and_same_title_hint(self):
        rows = [
            {"url": "https://example.com/a", "title": "Same", "feed": "F1",
             "time_utc": "2026-12-25T06:00:00+00:00"},
            {"url": "https://example.com/a", "title": "Same", "feed": "F2",
             "time_utc": "2026-12-25T05:00:00+00:00"},
            {"url": "https://example.com/b", "title": "same", "feed": "F3",
             "time_utc": "2026-12-25T04:00:00+00:00"},
        ]
        leads = radar.merge(rows)
        self.assertEqual(len(leads), 2)
        self.assertEqual(leads[0]["also_listed"][0]["feed"], "F2")
        self.assertEqual(leads[1]["same_title_as"], "https://example.com/a")


class OpmlTests(unittest.TestCase):
    def test_opml_round_trip_shape(self):
        root = ET.fromstring(radar.opml_for(radar.FEEDS))
        outlines = root.findall(".//outline[@type='rss']")
        self.assertEqual(len(outlines), len(radar.FEEDS))
        self.assertTrue(all(o.get("xmlUrl", "").startswith("https://")
                            for o in outlines))


class FeedListTests(unittest.TestCase):
    def test_feeds_well_formed_and_unique(self):
        self.assertEqual(len({url for _, _, url in radar.FEEDS}), len(radar.FEEDS))
        for group, name, url in radar.FEEDS:
            self.assertIn(group, radar.GROUPS)
            self.assertTrue(name and radar.canonical(url), (group, name, url))


if __name__ == "__main__":
    unittest.main()
