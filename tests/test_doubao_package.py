"""Exercise actual Doubao ZIP helpers and their MCP-only business boundary."""
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("doubao_package_build", ROOT / "scripts/build.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class DoubaoPackageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.package = self.directory / "doubao.zip"
        self.assertEqual(builder.build("doubao", self.package), "0.1.0")
        with zipfile.ZipFile(self.package) as archive:
            self.assertIn("skills/wordtower/scripts/rss.py", archive.namelist())
            self.assertIn("skills/wordtower/scripts/youtube_subscription.py", archive.namelist())
            self.assertIn("skills/wordtower/scripts/bilibili_subscription.py", archive.namelist())
            self.assertIn("skills/wordtower/scripts/xiaoyuzhou_subscription.py", archive.namelist())
            self.assertEqual(len(archive.namelist()), 23)
            archive.extractall(self.directory)
        self.skill = self.directory / "skills/wordtower"
        self.assertIn("用户明确要求导入 B 站视频", (self.skill / "SKILL.md").read_text(encoding="utf-8"))

    def run_script(self, name, *arguments):
        return subprocess.run([sys.executable, str(self.skill / "scripts" / name), *map(str, arguments)],
            env=dict(os.environ, WORDTOWER_API_KEY="wtk-" + "a" * 24),
            capture_output=True, text=True, cwd=self.directory)

    def test_package_uses_shared_business_routes_and_doubao_connection(self):
        text = (self.skill / "SKILL.md").read_text()
        self.assertIn('  version: "0.1.0"', text)
        self.assertIn('  display_name: "词塔英语"', text)
        self.assertIn("本 Plugin 的词塔 MCP 工具", text)
        self.assertNotIn("WorkBuddy", text)
        self.assertNotIn("https://", text)
        self.assertNotIn("连接凭据从用户本地", text)
        self.assertFalse((self.skill / "config.json").exists())
        self.assertTrue((self.skill / "assets/icon.png").is_file())
        for name in ("epub_select.py", "readpilot_validate.py", "youtube_subtitles.py"):
            self.assertEqual((self.skill / "scripts" / name).read_bytes(), (builder.SKILL / "scripts" / name).read_bytes())
            result = self.run_script(name, "--help")
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_plugin_manifest_matches_service_and_secret_input(self):
        plugin = json.loads((self.directory / "plugin.json").read_text())
        mcp = json.loads((self.directory / "mcp.json").read_text())
        extension = plugin["extensions"]["com.doubao"]
        self.assertEqual(set(extension["mcpServers"]), set(mcp["mcpServers"]))
        self.assertEqual(mcp["mcpServers"]["wordtower"], {
            "type": "streamable-http", "url": builder.MCP_URL})
        auth = json.loads((self.directory / "com.doubao/auth/wordtower.json").read_text())
        self.assertTrue(auth["credentials"][0]["secret"])
        self.assertEqual(auth["injections"], [{
            "target": "header", "name": "Authorization", "value": "Bearer ${apiKey}"}])
        self.assertNotIn("headers", mcp["mcpServers"]["wordtower"])
        import struct
        icon = self.directory / extension["icon"][2:]
        self.assertEqual(struct.unpack(">II", icon.read_bytes()[16:24]), (512, 512))
        self.assertLessEqual(icon.stat().st_size, 500 * 1024)
        header = (self.skill / "SKILL.md").read_text().split("---", 2)[1]
        keys = re.findall(r"^([a-z_]+):", header, re.M)
        self.assertEqual(keys, ["name", "description", "metadata"])
        for field in ("display_name", "display_description", "icon"):
            self.assertRegex(header, r"(?m)^  " + field + r': ".+"$')
        self.assertIn('  icon: "./assets/icon.png"', header)

    def test_invalid_static_auth_or_service_association_fails_before_build(self):
        read = builder.read
        cases = ("secret", "header", "association")
        for case in cases:
            def changed(root, name):
                data = read(root, name)
                if root != builder.DOUBAO:
                    return data
                if case == "secret" and name == "com.doubao/auth/wordtower.json":
                    value = json.loads(data)
                    value["credentials"][0]["secret"] = False
                    return json.dumps(value).encode()
                if case == "header" and name == "mcp.json":
                    value = json.loads(data)
                    value["mcpServers"]["wordtower"]["headers"] = {"Authorization": "Bearer fixed-value"}
                    return json.dumps(value).encode()
                if case == "association" and name == "plugin.json":
                    value = json.loads(data)
                    value["extensions"]["com.doubao"]["mcpServers"] = {}
                    return json.dumps(value).encode()
                return data
            with self.subTest(case=case), patch.object(builder, "read", side_effect=changed), self.assertRaises(ValueError):
                builder.build("doubao", self.package)

    def test_prepare_text_and_json3_without_gateway_configuration(self):
        text = self.directory / "article.txt"
        text.write_text("Hello learner.")
        result = self.run_script("request.py", "--text", text, "--prepare-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["text"], "Hello learner.")
        subtitle = self.directory / "captions.json3"
        subtitle.write_text(json.dumps({"events": [{"tStartMs": 1000, "dDurationMs": 2000,
            "segs": [{"utf8": "Hello ", "tOffsetMs": 0}, {"utf8": "world", "tOffsetMs": 500}]}]}))
        result = self.run_script("request.py", "--youtube", "https://youtu.be/aDblEBU41nA",
                                 "--subtitles", subtitle, "--prepare-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        cue = json.loads(result.stdout)["subtitles"][0]
        self.assertEqual(cue["segs"][1]["tOffsetMs"], 500)
        self.assertEqual(cue["text"], "Hello world")

    def test_gateway_modes_are_rejected_before_loading_config_or_key(self):
        request = self.directory / "request.json"
        request.write_text('{"api_name":"/courses/list"}')
        result = self.run_script("request.py", request)
        self.assertEqual(result.returncode, 2)
        self.assertIn("business calls use MCP", result.stderr)
        result = self.run_script("export.py", request, "--output", self.directory / "out.json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--bundle", result.stderr)
        self.assertFalse((self.directory / "out.json").exists())

    def test_mcp_export_bundle_generates_local_file(self):
        source = self.directory / "stats.json"
        source.write_text(json.dumps({"format_version": "wordtower.statistics.v1", "timezone": "Asia/Shanghai",
            "days": [{"date": "2026-11-16", "reading_valid_seconds": 120}]}))
        target = self.directory / "stats.csv"
        result = self.run_script("export.py", source, "--bundle", "--output", target, "--format", "csv")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Asia/Shanghai,2026-11-16,120", target.read_text())

    def test_epub_preparation_uses_actual_bytes_and_hash(self):
        import hashlib
        epub = self.directory / "selected.epub"
        epub.write_bytes(b"selected EPUB bytes")
        result = self.run_script("request.py", "--epub", epub, "--prepare-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        request = json.loads(result.stdout)
        self.assertEqual(request["api_name"], "/imports/upload-url")
        self.assertEqual(request["size_bytes"], epub.stat().st_size)
        self.assertEqual(request["sha256"], hashlib.sha256(epub.read_bytes()).hexdigest())

    def test_signed_upload_remains_available_without_wordtower_credentials(self):
        import hashlib
        epub = self.directory / "selected.epub"
        epub.write_bytes(b"selected EPUB bytes")
        upload = self.directory / "upload.json"
        upload.write_text(json.dumps({"data": {"upload_id": "a" * 32,
            "upload_url": "https://bucket.cos.ap-test.myqcloud.com/private/book.epub?signature=private",
            "headers": {"Content-Type": "application/epub+zip"}}}))
        spec = importlib.util.spec_from_file_location("doubao_request", self.skill / "scripts/request.py")
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        requests = []
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, count): return b""
        class Opener:
            def open(self, request, timeout):
                requests.append(request)
                return Response()
        arguments = ["request.py", "--epub", str(epub), "--upload-response", str(upload),
                     "--expected-sha256", hashlib.sha256(epub.read_bytes()).hexdigest()]
        with patch.object(sys, "argv", arguments), patch.object(helper, "build_opener", return_value=Opener()), \
             patch.object(helper, "load_config", side_effect=AssertionError("must not read gateway config")), \
             patch("builtins.print") as output:
            helper.main()
        self.assertEqual(json.loads(output.call_args.args[0])["upload_id"], "a" * 32)
        self.assertEqual(requests[0].get_method(), "PUT")
        self.assertEqual(requests[0].data, epub.read_bytes())
        self.assertNotIn("authorization", {key.lower() for key, value in requests[0].header_items()})
        epub.write_bytes(b"changed after quote")
        result = self.run_script("request.py", *arguments[1:])
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("WORDTOWER_API_KEY", result.stderr)
        self.assertNotIn("signature=private", result.stdout + result.stderr)

    def test_references_are_present_and_do_not_use_gateway_protocol(self):
        for document in self.skill.rglob("*.md"):
            text = document.read_text()
            for target in re.findall(r"\]\(([^)]+)\)", text):
                path = target.split("#", 1)[0]
                if path and not path.startswith(("http:", "https:")):
                    self.assertTrue((document.parent / path).is_file(), (document.name, path))
        protocol = (self.skill / "references/protocol.md").read_text()
        self.assertIn("豆包工作", protocol)
        self.assertNotIn("WorkBuddy", protocol)
        self.assertNotIn("Authorization:", protocol)

    def test_oversize_resource_does_not_replace_existing_archive(self):
        original = self.package.read_bytes()
        real_read = builder.read
        def oversized(root, name):
            if root == builder.DOUBAO and name == "com.doubao/assets/icon.png":
                return b"x" * (2 * 1024 * 1024 + 1)
            return real_read(root, name)
        with patch.object(builder, "read", side_effect=oversized), self.assertRaises(ValueError):
            builder.build("doubao", self.package)
        self.assertEqual(self.package.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
