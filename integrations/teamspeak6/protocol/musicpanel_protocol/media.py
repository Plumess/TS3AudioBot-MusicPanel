import re
from urllib.parse import parse_qs, urlsplit


def link_hint(text):
    try:
        url = urlsplit(text.strip())
        host = url.hostname
        if (url.scheme != "https" or not host or url.username is not None or url.password is not None
                or url.port not in (None, 443) or len(text.encode()) > 380
                or any(ord(char) < 33 or char == "\\" for char in text.strip())):
            return None
        if host == "music.163.com":
            item = urlsplit(url.fragment) if url.fragment.startswith("/") else url
            kind = item.path.rstrip("/").removeprefix("/")
            song_id = parse_qs(item.query).get("id", [""])[0]
            if kind in ("song", "playlist", "album") and re.fullmatch(r"[1-9][0-9]{0,19}", song_id):
                return "yun", kind, song_id
        path = url.path.lower()
        main = host in ("www.bilibili.com", "bilibili.com")
        if (main or host == "m.bilibili.com") and path.startswith("/video/"):
            bvid = url.path.strip("/").split("/")[-1]
            if re.fullmatch(r"(?:BV[A-Za-z0-9]{10}|av[1-9][0-9]{0,18})", bvid):
                return "bili", "video", bvid
        if host == "b23.tv" and re.fullmatch(r"/[A-Za-z0-9]{1,30}/?", path):
            return "bili", "short", url.path.strip("/")
        if ((main and path.startswith(("/list/", "/medialist/detail/ml", "/medialist/play/")))
                or (host == "space.bilibili.com" and re.fullmatch(
                    r"/[0-9]+/(?:favlist|lists/[0-9]+|channel/(?:collectiondetail|seriesdetail))/?", path))):
            return "bili", "collection", ""
    except ValueError:
        pass
    return None
