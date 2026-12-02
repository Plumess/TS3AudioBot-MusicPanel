"""Fetch bounded media details on the gateway, only from known origins."""

import base64
from collections import OrderedDict
import json
import re
import threading
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


IMAGE_LIMIT = 192 * 1024
LYRIC_LIMIT = 80 * 1024
SUFFIX = {"yun": ".music.126.net", "bili": ".hdslb.com"}
STAMP = re.compile(r"\[(\d{1,3}):([0-5]?\d)(?:[.:](\d{1,3}))?\]")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def cover_url(source, value):
    try:
        uri = urlsplit(value or "")
        if (source not in SUFFIX or uri.scheme != "https" or not uri.hostname
                or not uri.hostname.endswith(SUFFIX[source]) or uri.username is not None
                or uri.password is not None or uri.port not in (None, 443) or uri.fragment
                or not uri.path.startswith("/") or len(value) > 360
                or any(ord(char) < 33 or char == "\\" for char in value)):
            return None
        if source == "yun" and not uri.query:
            return uri._replace(query="param=128y128").geturl()
        if source == "bili" and uri.path.startswith("/bfs/"):
            return uri._replace(path=uri.path.split("@", 1)[0] + "@128w_128h_1c.jpg", query="").geturl()
        return uri.geturl()
    except (ValueError, TypeError):
        return None


def image_format(data):
    """Reject unknown formats and oversized decoded dimensions."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24 and data[12:16] == b"IHDR":
        dimensions = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        return "png" if all(0 < d <= 2048 for d in dimensions) else None
    if not data.startswith(b"\xff\xd8"):
        return None
    cursor = 2
    while cursor + 4 < len(data) and data[cursor] == 0xFF:
        cursor += 1
        while cursor < len(data) and data[cursor] == 0xFF:
            cursor += 1
        if cursor + 2 >= len(data):
            break
        marker = data[cursor]
        length = int.from_bytes(data[cursor + 1:cursor + 3], "big")
        if length < 2 or cursor + 1 + length > len(data) or marker == 0xDA:
            break
        if marker in (0xC0, 0xC1, 0xC2) and length >= 8:
            dimensions = int.from_bytes(data[cursor + 4:cursor + 6], "big"), int.from_bytes(data[cursor + 6:cursor + 8], "big")
            return "jpeg" if all(0 < d <= 2048 for d in dimensions) else None
        cursor += 1 + length
    return None


def lrc_lines(value):
    if not isinstance(value, str) or len(value.encode("utf-8")) > LYRIC_LIMIT:
        return []
    match = re.search(r"^\[offset:([+-]?\d{1,6})\]\r?$", value, re.M | re.I)
    offset = int(match[1]) if match else 0
    lines = {}
    for line in value.splitlines():
        cursor = 0
        stamps = []
        while match := STAMP.match(line, cursor):
            minute, second, fraction = match.groups()
            stamps.append(max(0, (int(minute) * 60 + int(second)) * 1000
                              + int((fraction or "").ljust(3, "0")) + offset))
            cursor = match.end()
        text = "".join(char for char in line[cursor:].strip() if char.isprintable())[:180]
        for stamp in stamps:
            if stamp < 86400 * 1000 and (stamp not in lines or text):
                lines[stamp] = text
    return [[stamp, lines[stamp]] for stamp in sorted(lines)[:400]]


class Metadata:
    def __init__(self, lyrics_api=None):
        if lyrics_api:
            uri = urlsplit(lyrics_api)
            if (uri.scheme not in ("http", "https") or not uri.hostname or uri.username is not None
                    or uri.password is not None or uri.query or uri.fragment):
                raise ValueError("Invalid lyrics API address")
        self.lyrics_api = lyrics_api.rstrip("/") if lyrics_api else None
        self.media = build_opener(ProxyHandler({}), NoRedirect())
        self.local = build_opener(ProxyHandler({}), NoRedirect())
        self.cache = OrderedDict()
        self.guard = threading.Lock()

    def cached(self, key, load):
        with self.guard:
            entry = self.cache.get(key)
            if entry and time.monotonic() < entry[0]:
                self.cache.move_to_end(key)
                return entry[1]
        try:
            value = load()
        except (OSError, URLError, ValueError, TypeError):
            value = None
        with self.guard:
            self.cache[key] = (time.monotonic() + (600 if value else 60), value)
            self.cache.move_to_end(key)
            while len(self.cache) > 8:
                self.cache.popitem(last=False)
        return value

    @staticmethod
    def get(opener, url, limit):
        request = Request(url, headers={"User-Agent": "MusicPanel/1", "Accept-Encoding": "identity"})
        with opener.open(request, timeout=3) as response:
            if response.status != 200:
                return b""
            data = response.read(limit + 1)
            return data if len(data) <= limit else b""

    def details(self, track, want_cover, want_lyrics):
        result = {}
        url = cover_url(track.get("source"), track.get("cover"))
        if want_cover and url:
            def read_cover():
                data = self.get(self.media, url, IMAGE_LIMIT)
                kind = image_format(data)
                return {"type": kind, "data": base64.b64encode(data).decode("ascii")} if kind else None
            result["cover"] = self.cached(("cover", url), read_cover)

        song_id = track.get("song_id")
        if (want_lyrics and self.lyrics_api and track.get("source") == "yun"
                and isinstance(song_id, str) and re.fullmatch(r"[1-9]\d{0,19}", song_id)):
            def read_lyrics():
                data = self.get(self.local, f"{self.lyrics_api}/lyric?id={song_id}", LYRIC_LIMIT)
                parsed = json.loads(data)
                lrc = parsed.get("lrc") if isinstance(parsed, dict) else None
                return lrc_lines(lrc.get("lyric") if isinstance(lrc, dict) else None)
            result["lyrics"] = self.cached(("lyrics", song_id), read_lyrics) or []
        return result
