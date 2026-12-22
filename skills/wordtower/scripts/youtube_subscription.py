#!/usr/bin/env python3
"""Subscribe to a public YouTube channel or playlist. Fetch metadata only."""
import argparse
import http.client
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import parse_qs, quote, unquote, urlsplit

PREVIEW = "/subscriptions/youtube/preview"
CHANNEL = re.compile(r"UC[A-Za-z0-9_-]{22}")
PLAYLIST = re.compile(r"(?:PL[A-Za-z0-9_-]{10,62}|UU[A-Za-z0-9_-]{22})")
VIDEO = re.compile(r"[A-Za-z0-9_-]{11}")
BASE = "https://www.youtube.com"
LIMIT = 2000


class DirectoryError(ValueError):
    """Safe, user-facing failure without page data or tokens."""


def target(raw):
    raw = raw.strip()
    if raw.startswith("@"):
        raw = BASE + "/" + raw
    parts = urlsplit(raw)
    if (parts.scheme not in ("http", "https") or parts.netloc.lower() not in
            ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be")
            or re.search(r"[\x00-\x20\\]", raw)):
        raise DirectoryError("请提供公开的 YouTube 频道或播放列表")
    path = unquote(parts.path).rstrip("/")
    lists = parse_qs(parts.query, keep_blank_values=True).get("list", [])
    if lists:
        if (len(lists) != 1 or not PLAYLIST.fullmatch(lists[0]) or
                not (path in ("/playlist", "/watch") or path.startswith("/shorts/") or parts.hostname == "youtu.be")):
            raise DirectoryError("不支持此播放列表")
        if lists[0].startswith("UU"):
            return "channel/UC" + lists[0][2:], None
        return None, lists[0]
    match = re.fullmatch(r"/(channel/UC[A-Za-z0-9_-]{22}|(?:@|c/|user/)[\w.-]{1,100})"
                         r"(?:/(?:videos|featured|shorts|streams|playlists|about|community|live))?", path)
    if not match or parts.hostname == "youtu.be" or match[1].split("/")[-1] in (".", ".."):
        raise DirectoryError("单视频不能订阅，请选择公开频道或播放列表")
    return match[1], None


def read(path, body=None):
    # Only contact the canonical HTTPS host. No gateway credentials, cookies or external redirects.
    conn = http.client.HTTPSConnection("www.youtube.com", timeout=20)
    try:
        headers = {"User-Agent": "WordTower/0.9.1", "Accept-Language": "en-US,en"}
        if body:
            headers["Content-Type"] = "application/json"
        conn.request("POST" if body else "GET", path, json.dumps(body) if body else None, headers)
        res = conn.getresponse()
        if res.status != 200:
            raise DirectoryError(f"YouTube HTTP {res.status}，请稍后重试或使用标准频道地址")
        data = res.read(12 * 1024 * 1024 + 1)
        if len(data) > 12 * 1024 * 1024:
            raise DirectoryError("YouTube 目录页面过大")
        return data.decode()
    finally:
        conn.close()


def embedded(html, pattern):
    marker = re.search(pattern, html)
    if not marker:
        raise DirectoryError("未取得公开目录，请检查链接和网络")
    return json.JSONDecoder().raw_decode(html, marker.end())[0]


def initial(html):
    return embedded(html, r'(?:\bytInitialData|window\["ytInitialData"\])\s*=\s*')


def playlist_page(pid, fetch):
    path = "/playlist?list=" + pid + "&hl=en"
    page = fetch(path)
    try:
        return page, initial(page)
    except (DirectoryError, json.JSONDecodeError):
        # A transient 200 page may omit ytInitialData. Retry only the read once.
        time.sleep(1)
        page = fetch(path)
        return page, initial(page)


def nested(value, key):
    if isinstance(value, dict):
        for name, child in value.items():
            if name == key:
                yield child
            else:
                yield from nested(child, key)
    elif isinstance(value, list):
        for child in value:
            yield from nested(child, key)


def first(value, key):
    return next(nested(value, key), None)


def text(value):
    if isinstance(value, str):
        return value.strip()
    value = value or {}
    return (value.get("simpleText") or value.get("content") or
            "".join(run.get("text", "") for run in value.get("runs", []))).strip()


def resolve(route, fetch):
    if route.startswith("channel/"):
        return route[8:], ""
    html = fetch("/" + quote(route, safe="@/") + "/videos?hl=en")
    match = re.search(r'<link\s+rel="canonical"\s+href="https://www\.youtube\.com/channel/(UC[\w-]{22})/?"',
                      html.split("</head>")[0])
    canonical = match[1] if match else None
    try:
        channel = initial(html).get("metadata", {}).get("channelMetadataRenderer", {})
    except ValueError:
        if not canonical:
            raise
        channel = {}
    cid = channel.get("externalId") or canonical
    if not CHANNEL.fullmatch(cid or "") or (canonical and canonical != cid):
        raise DirectoryError("无法确认频道身份")
    return cid, text(channel.get("title"))


FORMATS = ("lockupViewModel", "playlistVideoRenderer", "compactVideoRenderer",
           "videoWithContextRenderer", "videoRenderer")


def rows(data, more=False):
    groups = (nested(data, "continuationItems") if more else
              (section.get("contents", []) for key in ("playlistVideoListRenderer", "itemSectionRenderer")
               for section in nested(data.get("contents"), key)))
    best = max((g for g in groups if any(k in r for r in g for k in FORMATS)), key=len, default=None)
    if not best:
        raise DirectoryError("未找到公开视频或分页不完整")
    return best


def episode(row):
    item = next((row[k] for k in FORMATS if k in row), {})
    if item.get("isPlayable") is False:
        return None
    vid = item.get("contentId") or first(item, "videoId")
    lock = first(item.get("metadata"), "lockupMetadataViewModel") or {}
    title = text(lock.get("title") or item.get("title") or item.get("headline"))
    if not VIDEO.fullmatch(vid or "") or not title:
        raise DirectoryError("目录中存在无法确认的视频")
    entry = {"video_id": vid, "title": title[:255]}
    badge = first(item.get("contentImage"), "thumbnailBadgeViewModel") or {}
    duration = text(badge.get("text") or item.get("lengthText"))
    if re.fullmatch(r"(?:\d{1,2}:){1,2}\d\d", duration):
        seconds = 0
        for part in duration.split(":"):
            seconds = seconds * 60 + int(part)
        entry["duration_ms"] = seconds * 1000
    return entry


def channel_dates(cid, fetch):
    # Only exact video matches may establish the initial high-water mark.
    xml = fetch("/feeds/videos.xml?channel_id=" + cid)
    if "<!DOCTYPE" in xml or "<!ENTITY" in xml:
        raise DirectoryError("频道发布时间源格式异常")
    root = ET.fromstring(xml)
    feed_id = (root.findtext("{*}channelId") or "").strip()
    if root.tag.split("}")[-1] != "feed" or feed_id not in (cid, cid[2:]):
        raise DirectoryError("无法核对频道发布时间来源")
    result = {}
    for row in root.findall("{*}entry"):
        vid = (row.findtext("{*}videoId") or "").strip()
        raw_date = (row.findtext("{*}published") or "").strip()
        try:
            date = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
            if date.tzinfo and 1970 <= date.year <= 9998 and date <= datetime.now(timezone.utc):
                result[vid] = date.astimezone(timezone.utc).isoformat()
        except (ValueError, OverflowError):
            continue
    return result


def prepare(raw, fetch=read):
    route, pid = target(raw)
    cid = title = ""
    if route:
        cid, title = resolve(route, fetch)
        pid = "UU" + cid[2:]
    page, data = playlist_page(pid, fetch)
    header = data.get("header", {})
    if first(header, "playlistId") != pid:
        raise DirectoryError("播放列表身份不匹配或不可访问")
    renderer = header.get("playlistHeaderRenderer", {})
    owner = text(renderer.get("ownerText"))
    title = (title or (owner if cid else "") or first(data.get("metadata"), "title") or
             text(renderer.get("title")) or first(header, "pageTitle") or "").strip()
    if not title:
        raise DirectoryError("无法确认节目名称")
    total = text(renderer.get("numVideosText")).split(" ")[0].replace(",", "")
    entries, seen, tokens = [], set(), set()
    result = {"api_name": PREVIEW, "title": title[:255], "episodes": entries,
              "channel_id" if cid else "playlist_id": cid or pid, "coverage": "full"}
    dates = channel_dates(cid, fetch) if cid else {}
    scanned = 0
    while True:
        token = None
        for row in rows(data, bool(tokens)):
            continuation = row.get("continuationItemRenderer") or row.get("continuationItemViewModel")
            if continuation:
                candidate = first(continuation, "token")
                if token or not isinstance(candidate, str) or not candidate:
                    raise DirectoryError("无效的分页信息")
                token = candidate
                continue
            scanned += 1
            entry = episode(row)
            if entry and entry["video_id"] not in seen:
                seen.add(entry["video_id"])
                if entry["video_id"] in dates:
                    entry["published_at"] = dates[entry["video_id"]]
                entries.append(entry)
        if len(entries) > LIMIT or (len(entries) == LIMIT and token):
            if not cid:
                raise DirectoryError("播放列表超过 2000 集，请选择较小的播放列表")
            del entries[LIMIT:]
            result["coverage"] = "window"
            break
        if not token:
            if not entries or (total.isdigit() and int(total) != scanned):
                raise DirectoryError("目录缺失或数量不一致，请稍后重新获取")
            break
        if token in tokens or len(tokens) >= 100:
            raise DirectoryError("分页重复或超限，无法确认完整目录")
        tokens.add(token)
        client = embedded(page, r'"INNERTUBE_CONTEXT"\s*:\s*')["client"]
        context = {"client": {key: client[key] for key in ("hl", "gl", "clientName", "clientVersion")}}
        data = json.loads(fetch("/youtubei/v1/browse", {"context": context, "continuation": token}))
    if cid and not any("published_at" in entry for entry in entries):
        raise DirectoryError("未能核对频道最近视频的发布时间，暂不能建立追更起点，请稍后重试")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--prepare-only", action="store_true")
    group.add_argument("--preview-only", action="store_true")
    group.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if bool(args.source) == args.list:
        parser.error("Provide a channel, a playlist or --list")
    import rss
    try:
        result = rss.subscribe(args, PREVIEW, lambda: prepare(args.source), "youtube")
        print(json.dumps(result, ensure_ascii=False))
    except DirectoryError as error:
        raise SystemExit(str(error)) from None
    except (OSError, http.client.HTTPException, ET.ParseError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise SystemExit("无法确认 YouTube 目录或词塔连接。请检查公开地址、网络、目录容量及导入授权。") from None


if __name__ == "__main__":
    main()
