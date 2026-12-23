#!/usr/bin/env python3
"""Prepare a public Bilibili season or multi-part BV for a directory-only subscription."""
import argparse
from datetime import datetime, timezone
import http.client
import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, build_opener

PREVIEW = "/subscriptions/bilibili/preview"
VIEW = "/x/web-interface/view"
ARCHIVES = "/x/polymer/web-space/seasons_archives_list"
LIMIT = 2000


class DirectoryError(ValueError):
    pass


def require(ok, message="B 站目录信息不完整，请核对公开链接或稍后重试。"):
    if not ok:
        raise DirectoryError(message)


def read(path, **params):
    from request import NoRedirect
    require(path in (VIEW, ARCHIVES))
    url = "https://api.bilibili.com" + path + "?" + urlencode(params)
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"})
    with build_opener(NoRedirect).open(req, timeout=15) as response:
        data = response.read(16 * 1024 * 1024 + 1)
    require(len(data) <= 16 * 1024 * 1024, "B 站目录响应过大。")
    doc = json.loads(data)
    require(doc.get("code") == 0 and isinstance(doc.get("data"), dict),
            "B 站暂未返回公开目录，请检查视频是否公开或稍后重试。")
    return doc["data"]


def number(value):
    require(re.fullmatch(r"[1-9]\d{0,31}", str(value), re.ASCII))
    return str(value)


def bv(value):
    require(re.fullmatch(r"BV[A-Za-z0-9]{10}", value or ""))
    return value


def label(value):
    require(isinstance(value, str) and value.strip())
    return value.strip()[:255]


def archives(fetch, mid, sid):
    rows = []
    for page in range(1, 21):
        result = fetch(ARCHIVES, mid=mid, season_id=sid, page_num=page, page_size=100, sort_reverse="false")
        meta = result["meta"]
        require(str(meta["mid"]) == mid and str(meta["season_id"]) == sid)
        total = int(result["page"]["total"])
        require(0 < total <= LIMIT, "B 站合集为空或超过 2000 集。")
        require(result["archives"] and result["page"]["page_num"] == page)
        rows.extend(result["archives"])
        if len(rows) >= total:
            require(len(rows) == total)
            return rows
    raise DirectoryError("无法确认完整的 B 站合集。")


def video(fetch, bvid):
    info = fetch(VIEW, bvid=bv(bvid))
    require(info["bvid"] == bvid and info.get("pages") and len(info["pages"]) == info["videos"])
    return info


def prepare(source, kind="auto", fetch=read):
    from request import bilibili_request
    url = urlsplit(source.strip())
    route = re.fullmatch(r"/([1-9][0-9]{0,31})/lists/([1-9][0-9]{0,31})/?", url.path)
    fallback = None
    if url.netloc == "space.bilibili.com" and route:
        require(url.scheme == "https" and kind != "pages" and parse_qs(url.query).get("type", ["season"]) == ["season"])
        mid, sid = route.groups()
        fallback = archives(fetch, mid, sid)
        bvid = bv(fallback[0]["bvid"])
        kind = "season"
    else:
        bvid = bilibili_request(source)["bvid"]
    info = video(fetch, bvid)
    season = info.get("ugc_season") or {}
    if kind == "auto":
        kind = "season" if season.get("id") and (season.get("sections") or season.get("ep_count", 0) > 1) else "pages"
    entries = []
    result = dict(api_name=PREVIEW, source_kind=kind, bvid=bvid, episodes=entries)
    author = (info.get("owner") or {}).get("name")
    if author:
        result["author"] = label(author)
    seen = set()

    def append(item):
        key = (item["bvid"], item.get("cid"))
        require(key not in seen, "B 站目录存在重复视频或分 P，请稍后重试。")
        require(len(entries) < LIMIT, "目录展开后超过 2000 集。")
        seen.add(key)
        entries.append(item)

    def parts(vid, pages, prefix=""):
        require(len(pages) >= 2, "未识别到多 P 或合集。单视频可按需导入待转录课程。")
        for i, part in enumerate(pages, 1):
            require(part["page"] == i)
            title = part.get("part") or f"P{i}"
            append(dict(bvid=vid, cid=number(part["cid"]), page=i, title=label(prefix + title),
                        duration_ms=int(part.get("duration") or 0) * 1000))

    if kind == "pages":
        result["title"] = label(info["title"])
        parts(bvid, info["pages"])
        return result
    require(kind == "season" and season.get("id"), "该视频没有可确认的公开合集。")
    owner = number(season.get("mid") or info["owner"]["mid"])
    season_id = number(season["id"])
    result.update(mid=owner, season_id=season_id, title=label(season["title"]))
    if fallback is not None:
        require((owner, season_id) == (mid, sid))
    rows = [entry for section in season.get("sections", []) for entry in section["episodes"]]
    expected = int(season.get("ep_count") or 0)
    if not rows or len(rows) < expected:
        rows = fallback or archives(fetch, owner, season_id)
        require(len(rows) >= expected)
    require(not expected or len(rows) == expected)
    videos = set()
    for row in rows:
        arc = row.get("arc") or row
        vid = bv(row.get("bvid") or arc.get("bvid"))
        require(vid not in videos)
        videos.add(vid)
        title = label(row.get("title") or arc.get("title"))
        pages = row.get("pages") or []
        if vid == bvid:
            pages = info["pages"]
        elif int(arc.get("videos") or 0) > len(pages) and int(arc["videos"]) > 1:
            pages = video(fetch, vid)["pages"]
        if len(pages) > 1:
            parts(vid, pages, title + " · ")
        else:
            item = dict(bvid=vid, title=title, duration_ms=int(arc.get("duration") or 0) * 1000)
            stamp = arc.get("pubdate") or row.get("pubdate")
            if stamp:
                item["published_at"] = datetime.fromtimestamp(int(stamp), timezone.utc).isoformat()
            append(item)
    require(bvid in videos and len(entries) >= 2, "合集目录不完整或仅有一个视频，未订阅。")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?")
    parser.add_argument("--kind", choices=("auto", "season", "pages"), default="auto")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--prepare-only", action="store_true")
    group.add_argument("--preview-only", action="store_true")
    group.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if bool(args.source) == args.list:
        parser.error("Provide a BV, a video link, a season link or --list")
    import rss
    try:
        result = rss.subscribe(args, PREVIEW, lambda: prepare(args.source, args.kind), "bilibili")
        print(json.dumps(result, ensure_ascii=False))
    except DirectoryError as error:
        raise SystemExit(str(error)) from None
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError):
        raise SystemExit("无法核对 B 站目录或词塔连接，请检查公开 BV 链接、网络和授权。") from None


if __name__ == "__main__":
    main()
