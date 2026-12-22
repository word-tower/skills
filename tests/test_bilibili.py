import json
from pathlib import Path
import subprocess
import sys
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "skills/wordtower/scripts/request.py"


class BilibiliTests(unittest.TestCase):
    def prepare(self, source, *extra):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--prepare-only", "--bilibili", source,
                               *extra], capture_output=True, text=True)

    def test_offline_parameters(self):
        raw = "https://www.bilibili.com/video/BV1Ji4y1P7Lu/?p=2&share_source=test"
        result = self.prepare(raw, "--title", "Speech")
        self.assertEqual(result.returncode, 0)
        data = json.loads(result.stdout)
        self.assertRegex(data.pop("idempotency_key"), "^[0-9a-f]{32}$")
        self.assertEqual(data, dict(api_name="/imports/bilibili", bvid="BV1Ji4y1P7Lu", title="Speech", page=2))
        self.assertEqual(json.loads(self.prepare("BV1Ji4y1P7Lu").stdout)["page"], 1)

    def test_reject_spoofed_link_and_ambiguous_part(self):
        for src in ("https://bilibili.com.example/video/BV1Ji4y1P7Lu",
                    "https://user@bilibili.com/video/BV1Ji4y1P7Lu",
                    "https://bilibili.com/video/BV1Ji4y1P7Lu?p=2&p=3",
                    "https://bilibili.com/video/BV1Ji4y1P7Lu?p=0",
                    "https://b23.tv/unknown"):
            self.assertNotEqual(self.prepare(src).returncode, 0)
