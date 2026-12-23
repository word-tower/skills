import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "skills/wordtower/scripts"
spec = importlib.util.spec_from_file_location("bilibili_subscription", ROOT / "bilibili_subscription.py")
bili = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bili)
BV = "BV1XY411J7aG"
OTHER = "BV1WW41147bm"


def info():
    return dict(bvid=BV, videos=2, title="Learn", owner=dict(name="Teacher", mid=11),
                pages=[dict(page=i, cid=100+i, part=f"P{i}", duration=15) for i in [1, 2]])


class BilibiliDirectoryTests(unittest.TestCase):
    def setUp(self):
        paths = patch.object(sys, "path", [str(ROOT), *sys.path])
        paths.start()
        self.addCleanup(paths.stop)

    def test_pages_strip_query_and_keep_stable_cids(self):
        def fetch(path, **params):
            self.assertEqual((path, params), (bili.VIEW, {"bvid": BV}))
            return info()

        doc = bili.prepare(f"https://www.bilibili.com/video/{BV}?p=2&share_source=secret", fetch=fetch)
        self.assertNotIn("secret", str(doc))
        self.assertEqual(doc["source_kind"], "pages")
        self.assertEqual([e["cid"] for e in doc["episodes"]], ["101", "102"])
        self.assertEqual(doc["episodes"][1]["duration_ms"], 15000)

    def test_season_and_explicit_pages(self):
        season = dict(id=22, mid=11, title="Course", ep_count=2, sections=[dict(episodes=[
            dict(bvid=BV, title="Parts", pages=info()["pages"]),
            dict(bvid=OTHER, title="Another", arc=dict(duration=20, pubdate=1730000000))])])
        def fetch(path, **params):
            if path == bili.ARCHIVES:
                return dict(meta=dict(mid=11, season_id=22), page=dict(total=2, page_num=1),
                            archives=[dict(bvid=BV), dict(bvid=OTHER)])
            return {**info(), "ugc_season": season}

        doc = bili.prepare(BV, fetch=fetch)
        self.assertEqual(doc, bili.prepare("https://space.bilibili.com/11/lists/22?type=season", fetch=fetch))
        self.assertEqual(doc["source_kind"], "season")
        self.assertEqual(len(doc["episodes"]), 3)
        self.assertNotIn("cid", doc["episodes"][2])
        self.assertIn("published_at", doc["episodes"][2])
        self.assertEqual(bili.prepare(BV, "pages", fetch)["source_kind"], "pages")
        with self.assertRaises(ValueError):
            bili.prepare("https://space.bilibili.com/11/lists/24?type=season", fetch=fetch)

    def test_reject_single_mismatched_or_partial_and_private_urls(self):
        for value in ("https://127.0.0.1/video/"+BV, "https://user@www.bilibili.com/video/"+BV,
                      "https://space.bilibili.com/11/lists/22?type=series"):
            with self.assertRaises(ValueError):
                bili.prepare(value, fetch=lambda *a, **k: self.fail("not a public BV"))
        for change in (dict(bvid=OTHER), dict(videos=3), dict(videos=1, pages=[info()["pages"][0]]),
                       dict(pages=[dict(page=1, cid=1), dict(page=2, cid=1)]),
                       dict(pages=[dict(page=1, cid=1), dict(page=3, cid=2)])):
            with self.assertRaises(ValueError):
                bili.prepare(BV, fetch=lambda *a, **k: {**info(), **change})

    def test_archive_fallback_requires_all_pages(self):
        def fetch(path, **params):
            if path == bili.VIEW:
                return {**info(), "ugc_season": dict(id=22, mid=11, title="Course", ep_count=2)}
            page = params["page_num"]
            return dict(meta=dict(mid=11, season_id=22), page=dict(total=2, page_num=page),
                        archives=[dict(bvid=BV if page == 1 else OTHER, title="Test")])
        self.assertEqual(len(bili.prepare(BV, fetch=fetch)["episodes"]), 3)
