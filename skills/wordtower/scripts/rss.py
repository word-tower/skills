#!/usr/bin/env python3
"""Subscribe to a public podcast without importing any courses."""
import argparse
from datetime import timezone
from email.utils import parsedate_to_datetime
import http.client
import ipaddress
import json
import re
import secrets
import socket
import sys
from urllib.parse import parse_qsl, urljoin, urlsplit
import xml.etree.ElementTree as ET

MAX_XML = 12 * 1024 * 1024


def check_url(url, feed=False):
    p = urlsplit(url)
    host = p.hostname or ""
    if (p.scheme not in ("http", "https") or p.username is not None
            or p.port not in (None, 443 if p.scheme == "https" else 80)
            or len(url) > 8192 or re.search(r"[\s\\\x00-\x1f]", url)
            or not re.fullmatch(r"(?:[a-z0-9-]{1,63}\.)+[a-z][a-z0-9-]{1,62}", host)
            or host.endswith((".local", ".localhost", ".internal", ".lan", ".home.arpa"))
            or feed and any(re.search("token|secret|password|auth|signature|api.?key", key, re.I)
                            for key, _ in parse_qsl(p.query, keep_blank_values=True))):
        raise ValueError("Expected a public podcast URL")
    return p


def public_connection(address, timeout, source_address=None):
    # Validate every answer, then connect to that exact address. HTTP Host and TLS
    # certificate verification still use the publisher's original hostname.
    answers = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
    for *_, target in answers:
        ip = ipaddress.ip_address(target[0])
        # TUN proxies commonly synthesize this benchmark range. Only allow
        # HTTPS here, with hostname verification and no credential headers.
        proxy_tls = address[1] == 443 and ip in ipaddress.ip_network("198.18.0.0/15")
        if (not ip.is_global and not proxy_tls) or ip.is_multicast or getattr(ip, "ipv4_mapped", None):
            raise ValueError("Non-public RSS address")
    for family, kind, proto, _, target in answers:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(timeout)
            sock.connect(target)
            return sock
        except OSError:
            sock.close()
    raise OSError("RSS host unavailable")


def fetch(url):
    for _ in range(6):
        p = check_url(url, feed=True)
        cls = http.client.HTTPSConnection if p.scheme == "https" else http.client.HTTPConnection
        conn = cls(p.hostname, timeout=20)
        conn._create_connection = public_connection
        try:
            conn.request("GET", (p.path or "/") + ("?" + p.query if p.query else ""),
                         headers={"User-Agent": "WordTower-RSS/1.0", "Accept": "application/rss+xml, application/xml, */*"})
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                url = urljoin(url, response.getheader("Location"))
                continue
            if response.status != 200:
                raise OSError("RSS unavailable")
            return response.read(MAX_XML + 1), url
        finally:
            conn.close()
    raise ValueError("Too many redirects")


def children(node, name):
    return (x for x in node if x.tag.split("}")[-1] == name)


def text(node, name):
    return next(((x.text or "").strip() for x in children(node, name)), "")


def parse(data, feed, base):
    check_url(feed, feed=True)
    if len(data) > MAX_XML or b"\0" in data or re.search(br"<!DOCTYPE|<!ENTITY", data, re.I):
        raise ValueError("Unsupported XML")
    channel = next(children(ET.fromstring(data), "channel"), None)
    if channel is None or not text(channel, "title"):
        raise ValueError("Missing podcast title")
    episodes, seen = [], set()
    result = dict(api_name="/subscriptions/preview", feed_url=feed,
                  title=text(channel, "title")[:255], episodes=episodes)
    if text(channel, "author"):
        result["author"] = text(channel, "author")[:255]
    size = len(json.dumps(result, ensure_ascii=False).encode())
    if any(link.get("rel") == "next" for link in children(channel, "link")):
        result["coverage"] = "window"
    for item in children(channel, "item"):
        enclosure = next(children(item, "enclosure"), None)
        if enclosure is None or not enclosure.get("url"):
            continue
        audio = urljoin(base, enclosure.get("url").strip()).split("#")[0]
        if not enclosure.get("type", "audio/").startswith("audio/") and not re.search(r"\.(mp3|m4a|wav|aac|ogg)(?:\?|$)", audio, re.I):
            continue
        check_url(audio)
        guid = text(item, "guid")
        key = guid or audio
        if key in seen:
            continue
        seen.add(key)
        entry = dict(title=text(item, "title")[:255] or f"Episode {len(episodes)+1}", audio_url=audio)
        if guid:
            entry["episode_guid"] = guid
        if text(item, "link"):
            link = urljoin(base, text(item, "link"))
            try:
                check_url(link)
                if link != audio:
                    entry["source_url"] = link
            except ValueError:
                pass  # Optional publisher web page.
        try:
            date = parsedate_to_datetime(text(item, "pubDate"))
            if date.tzinfo:
                entry["published_at"] = date.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except (ValueError, TypeError, OverflowError):
            pass
        duration = text(item, "duration")
        if re.fullmatch(r"(?:\d{1,4}:){0,2}\d{1,7}(?:\.\d+)?", duration):
            seconds = 0
            for part in duration.split(":"):
                seconds = seconds * 60 + float(part)
            if 0 < seconds <= 2147483:
                entry["duration_ms"] = round(seconds * 1000)
        size += len(json.dumps(entry, ensure_ascii=False).encode()) + 2
        if len(episodes) >= 2000 or size > 1024 * 1024 - 4096:
            result["coverage"] = "window"
            break
        episodes.append(entry)
    if not episodes:
        raise ValueError("No audio episodes found")
    return result


def run(args):
    def prepare():
        data, base = fetch(args.feed)
        return parse(data, args.feed, base)
    return subscribe(args, "/subscriptions/preview", prepare)


def subscribe(args, preview_api, prepare, origin=None):
    """Shared discovery, preview and idempotent submission for public directories."""
    if not args.prepare_only:
        import request
        config = request.load_config()
        if args.list:
            query = {"api_name": "/subscriptions/list"}
            if origin:
                query["origin_type"] = origin
            return request.call(query, config)
        operations = request.call({"api_name": "/_list"}, config)["data"]["operations"]
        if not {preview_api, "/subscriptions/create"} <= {x["api_name"] for x in operations}:
            raise SystemExit("当前连接不支持此订阅，请检查词塔版本和「导入课程」授权。")
    payload = prepare()
    if len(json.dumps(payload, ensure_ascii=False).encode()) > 1024 * 1024 - 1024:
        raise SystemExit("目录超过请求上限，请选择较小的公开目录。")
    if args.prepare_only:
        return payload
    preview = request.call(payload, config)
    if args.preview_only:
        return preview
    submission = dict(api_name="/subscriptions/create", preview_id=preview["data"]["preview_id"],
                      idempotency_key=secrets.token_hex(16))
    for attempt in range(2):
        try:
            response = request.call(submission, config)
            response["data"]["preview_episode_count"] = len(payload["episodes"])
            response["data"]["coverage"] = payload.get("coverage", "full")
            return response
        except (OSError, http.client.HTTPException, json.JSONDecodeError):
            if attempt:
                print(json.dumps({"result": "unknown", "retry": submission}), file=sys.stderr)
                raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("feed", nargs="?")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--prepare-only", action="store_true", help="Local RSS parsing only, for MCP")
    group.add_argument("--preview-only", action="store_true", help="Request preview, do not subscribe")
    group.add_argument("--list", action="store_true", help="List saved podcast subscriptions")
    args = parser.parse_args()
    if bool(args.feed) == args.list:
        parser.error("Provide one public RSS URL or --list")
    try:
        print(json.dumps(run(args), ensure_ascii=False))
    except (ValueError, OSError, http.client.HTTPException, ET.ParseError, KeyError):
        raise SystemExit("无法处理播客，请检查公开 RSS 地址、网络及词塔连接。") from None


if __name__ == "__main__":
    main()
