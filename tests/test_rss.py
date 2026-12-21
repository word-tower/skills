import importlib.util
from pathlib import Path
import socket
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("rss", Path(__file__).resolve().parents[1] / "skills/wordtower/scripts/rss.py")
rss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rss)

FEED = "https://podcasts.example/rss"


class TestRSS(unittest.TestCase):
    def test_directory(self):
        item = """<item><title>Play</title><guid>xyz</guid><duration>1:03</duration>
            <pubDate>Tue, 01 Jan 2019 08:00:00 +0800</pubDate>
            <enclosure url="/1.mp3" type="audio/mpeg"/></item>"""
        xml = "<rss><channel><title>Learn</title><link rel='next'/>" + item * 2 + "</channel></rss>"
        result = rss.parse(xml.encode(), FEED, FEED)
        self.assertEqual(result["coverage"], "window")
        self.assertEqual(result["episodes"], [
            dict(title="Play", episode_guid="xyz", audio_url="https://podcasts.example/1.mp3",
                 duration_ms=63000, published_at="2019-01-01T00:00:00Z")])

    def test_reject_unsafe_and_empty(self):
        for url in ("file:///tmp/data", "https://localhost/rss", "http://127.0.0.1/", "https://a:b@a.example/",
                    FEED+"?token=password", "http://a.example:1234/", "http://0x7f000001/"):
            with self.assertRaises(ValueError):
                rss.check_url(url, feed=True)
        for xml in (b"<!DOCTYPE rss><rss/>", b"<rss><channel><title>Empty</title></channel></rss>"):
            with self.assertRaises(ValueError):
                rss.parse(xml, FEED, FEED)

    def test_recheck_dns_and_redirect(self):
        with patch.object(socket, "getaddrinfo") as lookup, patch.object(socket, "socket") as connect:
            for host, port in [("127.0.0.1", 443), ("10.0.0.1", 443), ("::1", 443), ("198.18.0.1", 80)]:
                lookup.return_value = [(2, 1, 6, "", (host, port))]
                with self.assertRaises(ValueError):
                    rss.public_connection(("podcasts.example", port), 10)
            connect.assert_not_called()
            lookup.return_value = [(2, 1, 6, "", ("198.18.0.2", 443))]
            rss.public_connection(("podcasts.example", 443), 10)
            connect.return_value.connect.assert_called_once_with(("198.18.0.2", 443))
        with patch.object(rss.http.client, "HTTPSConnection") as constructor:
            response = constructor.return_value.getresponse.return_value
            response.status = 302
            response.getheader.return_value = "http://127.0.0.1/feed"
            with self.assertRaises(ValueError):
                rss.fetch(FEED)
            constructor.assert_called_once()
