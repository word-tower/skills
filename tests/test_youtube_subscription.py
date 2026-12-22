import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("youtube_subscription",
    Path(__file__).resolve().parents[1] / "skills/wordtower/scripts/youtube_subscription.py")
yt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(yt)

CID = "UC" + "a" * 22
PID = "PL" + "b" * 32
URL = "https://www.youtube.com/playlist?list=" + PID
NEXT = {"continuationItemViewModel": {"continuationCommand": {"token": "page2"}}}


def row(key):
    return {"lockupViewModel": {"contentId": key * 11,
            "metadata": {"lockupMetadataViewModel": {"title": {"content": "Sample"}}},
            "contentImage": {"thumbnailBadgeViewModel": {"text": "2:04"}}}}


def page(items, count, pid=PID):
    data = {"header": {"playlistHeaderRenderer": {"playlistId": pid, "title": {"simpleText": "Title"},
            "numVideosText": {"runs": [{"text": str(count)}, {"text": " videos"}]}}},
            "contents": {"playlistVideoListRenderer": {"contents": items}}}
    return ('"INNERTUBE_CONTEXT":{"client":{"hl":"en","gl":"US","clientName":"WEB","clientVersion":"1"}};'
            "var ytInitialData = " + json.dumps(data) + ";")


class SubscriptionTests(unittest.TestCase):
    def test_target_and_identity(self):
        self.assertEqual(yt.target("https://youtu.be/12345678901?list=" + PID), (None, PID))
        self.assertEqual(yt.target("https://www.youtube.com/playlist?list=UU" + CID[2:]),
                         ("channel/" + CID, None))
        for raw in ("https://youtube.com.evil.com/@x", "https://localhost/@foo", "@../x",
                    URL + "&list=" + PID, "https://youtu.be/12345678901", "https://youtube.com/watch?v=123"):
            with self.assertRaises(ValueError):
                yt.target(raw)
        with self.assertRaisesRegex(ValueError, "身份"):
            yt.prepare(URL, lambda _: page([row("a")], 1, PID + "c"))

    @patch.object(yt.time, "sleep")
    def test_incomplete_first_response_retried_once(self, sleep):
        pages = iter(["<html></html>", page([row("a")], 1)])
        self.assertEqual(len(yt.prepare(URL, lambda _: next(pages))["episodes"]), 1)
        sleep.assert_called_once()
        with self.assertRaises(yt.DirectoryError):
            yt.prepare(URL, lambda _: "<html></html>")
        self.assertEqual(sleep.call_count, 2)

    def test_paging_and_deduplication(self):
        def fetch(path, body=None):
            if body is None:
                return page([row("a"), NEXT], 3)
            self.assertEqual(path, "/youtubei/v1/browse")
            self.assertEqual(body["continuation"], "page2")
            return json.dumps({"continuationItems": [row("a"), row("b")]})
        data = yt.prepare(URL, fetch)
        self.assertEqual(len(data["episodes"]), 2)
        self.assertEqual(data["episodes"][0]["duration_ms"], 124000)
        self.assertEqual(data["coverage"], "full")

    def test_incomplete_or_oversize_playlist_is_rejected(self):
        def loop(path, body=None):
            return json.dumps({"continuationItems": [row("b"), NEXT]}) if body else page([row("a"), NEXT], 4)
        with self.assertRaisesRegex(ValueError, "重复"):
            yt.prepare(URL, loop)
        with self.assertRaisesRegex(ValueError, "数量"):
            yt.prepare(URL, lambda _: page([row("a")], 2))
        with patch.object(yt, "LIMIT", 1), self.assertRaisesRegex(ValueError, "超过"):
            yt.prepare(URL, loop)

    def test_window_with_exact_feed_match(self):
        def fetch(path):
            if path.startswith("/feeds/"):
                return ("<feed><channelId>" + CID[2:] + "</channelId><entry><videoId>" + "a"*11 +
                        "</videoId><published>2024-01-01T12:00:00Z</published></entry></feed>")
            return page([row("a"), row("b"), NEXT], 3, "UU" + CID[2:])
        with patch.object(yt, "LIMIT", 2):
            data = yt.prepare(yt.BASE + "/channel/" + CID, fetch)
        self.assertEqual(data["coverage"], "window")
        self.assertEqual(data["episodes"][0]["published_at"], "2024-01-01T12:00:00+00:00")
        self.assertNotIn("published_at", data["episodes"][1])
        with self.assertRaisesRegex(ValueError, "来源"):
            yt.channel_dates(CID, lambda _: "<feed><channelId>other</channelId></feed>")
