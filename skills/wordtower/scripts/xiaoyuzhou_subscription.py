#!/usr/bin/env python3
"""Read the recent public directory from a Xiaoyuzhou show page without downloading audio."""
import argparse
from html.parser import HTMLParser
import http.client
import json
import re
from urllib.parse import urlsplit

import rss

PREVIEW = "/subscriptions/xiaoyuzhou/preview"
HOST = "www.xiaoyuzhoufm.com"


class DirectoryError(ValueError):
    pass


class PageData(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        self.active = tag == "script" and dict(attrs).get("id") == "__NEXT_DATA__"

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.parts.append(data)


def show_id(source):
    url = rss.check_url(source)
    match = re.fullmatch(r"/podcast/([a-f0-9]{24})/?", url.path, re.I)
    if url.hostname not in (HOST, "xiaoyuzhoufm.com") or not match:
        raise DirectoryError("请提供小宇宙节目主页链接，单集链接不能用于订阅。")
    return match[1].lower()


def fetch(pid):
    conn = http.client.HTTPSConnection(HOST, timeout=20)
    conn._create_connection = rss.public_connection
    try:
        conn.request("GET", "/podcast/" + pid, headers={"Accept": "text/html", "User-Agent": "WordTower/1.0"})
        response = conn.getresponse()
        if response.status != 200:
            raise DirectoryError("暂时无法读取小宇宙公开主页。")
        data = response.read(rss.MAX_XML + 1)
        if len(data) > rss.MAX_XML:
            raise DirectoryError("节目主页过大。")
        return data.decode("utf-8")
    finally:
        conn.close()


def public_audio(item):
    if item.get("isPrivateMedia") or item.get("payType") not in (None, "", "FREE"):
        return None
    source = (item.get("media") or {}).get("source") or {}
    if source.get("mode") not in (None, "", "PUBLIC"):
        return None
    for url in (source.get("url"), (item.get("enclosure") or {}).get("url")):
        if isinstance(url, str):
            try:
                rss.check_url(url, feed=True)
                return url.split("#")[0]
            except ValueError:
                continue
    return None


def parse(pid, html):
    page = PageData()
    page.feed(html)
    page.close()
    show = json.loads("".join(page.parts))["props"]["pageProps"]["podcast"]
    total = show.get("episodeCount")
    if (show.get("pid") != pid or not isinstance(show.get("episodes"), list)
            or type(total) is not int or not 0 <= total <= 2147483647):
        raise DirectoryError("无法核对小宇宙节目或目录总数。")
    episodes, seen = [], set()
    for item in show["episodes"]:
        if not isinstance(item, dict) or item.get("pid") != pid:
            continue
        eid = str(item.get("eid")).lower()
        if eid in seen or not re.fullmatch("[a-f0-9]{24}", eid):
            continue
        audio = public_audio(item)
        if not audio:
            continue
        seen.add(eid)
        entry = dict(eid=eid, title=str(item.get("title") or "").strip()[:255] or "未命名单集", audio_url=audio)
        seconds = item.get("duration")
        if type(seconds) in (float, int) and 0 < seconds <= 2147483:
            entry["duration_ms"] = int(seconds * 1000 + 0.5)
        date = item.get("pubDate")
        if isinstance(date, str) and 0 < len(date) <= 64:
            entry["published_at"] = date
        episodes.append(entry)
    if not episodes:
        raise DirectoryError("小宇宙主页没有可用的公开完整音频，无法建立订阅。")
    if len(episodes) > min(total, 2000):
        raise DirectoryError("小宇宙节目目录数量异常。")
    return dict(api_name=PREVIEW, pid=pid, title=str(show.get("title") or "").strip()[:255] or "播客合集",
                author=str(show.get("author") or "").strip()[:255], episodes=episodes, coverage="window",
                total_count=total)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--prepare-only", action="store_true")
    group.add_argument("--preview-only", action="store_true")
    group.add_argument("--list", action="store_true", help="List podcast subscriptions")
    args = parser.parse_args()
    if bool(args.source) == args.list:
        parser.error("Provide a Xiaoyuzhou show URL or --list")
    try:
        pid = show_id(args.source) if args.source else None
        result = rss.subscribe(args, PREVIEW, lambda: parse(pid, fetch(pid)), "podcast")
        print(json.dumps(result, ensure_ascii=False))
    except DirectoryError as error:
        raise SystemExit(str(error)) from None
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise SystemExit("无法核对小宇宙目录或词塔连接，请检查公开节目主页、网络和授权。") from None


if __name__ == "__main__":
    main()
