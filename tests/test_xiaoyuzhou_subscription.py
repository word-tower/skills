import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "skills/wordtower/scripts"
sys.path.insert(0, str(ROOT))
import xiaoyuzhou_subscription as xyz
import request

PID = "a" * 24
URL = "https://www.xiaoyuzhoufm.com/podcast/" + PID


def item(n, **kwargs):
    return dict(dict(eid=f"{n:024x}", pid=PID, title=str(n), duration=3.75, payType="FREE",
                     enclosure={"url": f"https://media.xyzcdn.net/{n}.m4a"}), **kwargs)


def page(*entries, total=23):
    data = {"props": {"pageProps": {"podcast": dict(pid=PID, episodeCount=total, episodes=entries)}}}
    return '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(data) + "</script>"


class PublicDirectoryTests(unittest.TestCase):
    def test_only_use_matching_public_audio(self):
        html = page(item(1), item(1), item(2, pid="b"*24), item(3, payType="PAY"),
                    item(4, isPrivateMedia=True), item(5, media={"source": {"mode": "PRIVATE"}}),
                    item(6, enclosure={"url": "https://example.net/a?token=secret"}),
                    item(7, enclosure={"url": "http://127.0.0.1/"}), item(8, eid="bad"))
        result = xyz.parse(PID, html)
        self.assertEqual([x["title"] for x in result["episodes"]], ["1"])
        self.assertEqual(result["episodes"][0]["duration_ms"], 3750)
        self.assertEqual((result["coverage"], result["total_count"]), ("window", 23))

    def test_mismatched_or_empty_pages(self):
        for html in [page(), page(item(1), total=0), page(item(1), total=True), page(item(1)).replace(PID, "b"*24)]:
            with self.assertRaises(ValueError):
                xyz.parse(PID, html)

    def test_normalizes_show_only(self):
        self.assertEqual(xyz.show_id(URL + "?utm_source=share"), PID)
        for value in [URL.replace("podcast", "episode"), URL.replace(".com", ".com.example.com"),
                      URL.replace("www", "user@www"), URL + "/other"]:
            with self.assertRaises(ValueError):
                xyz.show_id(value)

    def test_discovery_before_fetch_and_no_course_calls(self):
        with (patch.object(sys, "argv", ["xyz", URL]), patch.object(request, "load_config", return_value={}),
              patch.object(xyz, "fetch", return_value=page(item(1))) as fetch,
              patch.object(request, "call") as call, patch("builtins.print")):
            call.return_value = {"data": {"operations": []}}
            with self.assertRaises(SystemExit):
                xyz.main()
            fetch.assert_not_called()
            call.reset_mock()
            call.side_effect = [{"data": {"operations": [{"api_name": xyz.PREVIEW}, {"api_name": "/subscriptions/create"}]}},
                                {"data": {"preview_id": "a"*32}}, {"data": {"course_count_added": 0}}]
            xyz.main()
            self.assertEqual([c.args[0]["api_name"] for c in call.call_args_list],
                             ["/_list", xyz.PREVIEW, "/subscriptions/create"])
            self.assertEqual(call.call_args.args[0]["preview_id"], "a"*32)
