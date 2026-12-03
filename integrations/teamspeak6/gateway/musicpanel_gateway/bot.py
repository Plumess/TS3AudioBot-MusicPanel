"""Loopback-only adapter to the bot command API, used by the authorized gateway."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import socket
import stat
import threading
from urllib.parse import urlsplit


from musicpanel_protocol import BotError


COMMANDS = {
    "volume", "ts6panel.state", "ts6panel.pause", "ts6panel.seek",
    "yun.play", "yun.add", "yun.list", "yun.panelqueue", "yun.paneledit", "yun.next", "yun.mode",
    "bili.play", "bili.list", "bili.queue", "bili.next", "bili.mode", "bili.shuffle",
}
YUN_MODES = ("顺序播放", "顺序循环", "随机播放", "随机循环")
QUEUE_PAGE_SIZE = 6
QUEUE_REVISION = re.compile(r"[0-9a-f]{32}")


def audio_source(url):
    try:
        uri = urlsplit(url)
        host = uri.hostname or ""
        if (host == "127.0.0.1" and uri.port == 18943 and
                re.fullmatch(r"/[0-9a-f]{32}/audio", uri.path)):
            return "bili"
    except ValueError:
        return ""
    if host == "music.163.com" or host.endswith((".music.126.net", ".music.163.com")):
        return "yun"
    if host in ("bilibili.com", "b23.tv") or host.endswith((".bilibili.com", ".bilivideo.com", ".bilivideo.cn", ".hdslb.com")):
        return "bili"
    return ""


def queue_value(source, value):
    if source == "bili":
        data = json.loads(value or "{}")
        titles = data.get("titles") or []
        mode = {"seq": 0, "random": 1}.get(data.get("mode"), -1)
        return mode, titles[:3], data.get("remaining", len(titles))
    value = value or ""
    current = re.search(r"^当前播放模式：[ \t]*(\S+)", value, re.M)
    mode_text = current[1] if current else ""
    if mode_text == "当顺序循环":
        mode_text = "顺序循环"
    mode = YUN_MODES.index(mode_text) if mode_text in YUN_MODES else -1
    titles = [re.sub(r"\[/?URL(?:=[^\]\r\n]*)?\]", "", item, flags=re.I)
              for item in re.findall(r"^\d{1,2}:[ \t]+(.+)$", value, re.M)]
    counts = re.search(r"^播放列表[^\r\n]*\[\d+/(\d+)\][ \t\r]*$", value, re.M)
    total = int(counts[1]) if counts else (0 if value.strip() == "播放列表为空" else None)
    return mode, titles[:3], total


def yun_queue_page(value, offset):
    page = json.loads(value)
    if not isinstance(page, dict):
        raise ValueError("Invalid queue page")
    mode, total, start, titles, revision = (page.get(name) for name in ("mode", "total", "offset", "titles", "revision"))
    ids = page.get("ids")
    if (type(mode) is not int or mode not in range(len(YUN_MODES))
            or type(total) is not int or not 0 <= total <= 2**31 - 1
            or type(start) is not int or start != offset
            or not isinstance(titles, list) or len(titles) != min(QUEUE_PAGE_SIZE, max(0, total - offset))
            or not all(isinstance(title, str) for title in titles)
            or not isinstance(revision, str) or not QUEUE_REVISION.fullmatch(revision)):
        raise ValueError("Invalid queue page")
    if ids is not None and (not isinstance(ids, list) or len(ids) != len(titles)
                            or not all(isinstance(entry, str) and QUEUE_REVISION.fullmatch(entry) for entry in ids)
                            or len(set(ids)) != len(ids)):
        raise ValueError("Invalid queue entry IDs")
    result = {"mode": mode, "total": total, "offset": offset, "titles": [title[:256] for title in titles],
              "revision": revision}
    if ids is not None:
        result["ids"] = ids
    return result


class SocketBot:
    """Use the selected bot's private local IPC instead of two management ports."""

    def __init__(self, config, secret):
        self.path = Path(config["socket"])
        self.config = config
        self.bot_uid = config.get("bot_uid")
        self.secret = secret
        self.history = []
        self.last_track = None
        self.context = threading.local()
        if (not self.path.is_absolute() or self.path.name != "panel.sock"
                or not isinstance(secret, str) or not re.fullmatch(r"[0-9a-f]{64}", secret)):
            raise ValueError("Invalid local bot configuration")

    @contextmanager
    def caller(self, uid, channel):
        self.context.peer = uid, channel
        try:
            yield
        finally:
            del self.context.peer

    def call(self, name, uid=None, channel=None, args=(), timeout=5):
        message = json.dumps({"key": self.secret, "op": name, "uid": uid, "channel": channel, "args": args},
                             ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        folder = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(folder)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise OSError("Local bot socket directory is not private")
            # The mounted data path can exceed Linux's Unix socket address length.
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(timeout)
                connection.connect(f"/proc/self/fd/{folder}/{self.path.name}")
                connection.sendall(message)
                with connection.makefile("rb") as stream:
                    payload = stream.readline(128 * 1024 + 1)
        finally:
            os.close(folder)
        try:
            reply = json.loads(payload) if payload.endswith(b"\n") and len(payload) <= 128 * 1024 else None
        except ValueError:
            reply = None
        if not isinstance(reply, dict):
            raise OSError("Invalid reply from local music bot")
        return reply

    def identity(self):
        value = self.call("identity", timeout=2).get("value")
        if not isinstance(value, dict) or value.get("serverUid") != self.config["server_uid"]:
            raise OSError("The local socket belongs to a different MusicPanel installation")
        return value.get("botUid")

    def shared_channel(self, uid):
        reply = self.call("presence", uid=uid, timeout=3)
        return reply.get("value") if reply.get("ok") else None

    def session_scope(self, uid):
        reply = self.call("presence", uid=uid, timeout=3)
        return (reply.get("value"), reply.get("controls") is True) if reply.get("ok") else (None, False)

    def command(self, name, *args, timeout=8):
        if name not in COMMANDS:
            raise ValueError("Unsupported bot command")
        try:
            uid, channel = self.context.peer
        except AttributeError:
            raise BotError("没有已授权的 TeamSpeak 用户") from None
        reply = self.call(name, uid, channel, [str(arg) for arg in args], timeout)
        if not reply.get("ok"):
            raise BotError({"different_channel": "你和机器人不在同一频道，或没有权限",
                            "read_only": "当前授权只能查看",
                            "invalid": "当前音源不支持此操作或参数"}.get(reply.get("error"), "机器人未完成操作"))
        result = reply.get("value")
        return result.get("Value", result) if isinstance(result, dict) else result

    def checked_state(self):
        try:
            result = json.loads(self.command("ts6panel.state"))
        except (TypeError, ValueError) as error:
            raise BotError("机器人模块没有返回有效状态") from error
        if not isinstance(result, dict) or result.get("botUid") != self.bot_uid:
            raise BotError("机器人实例与配置的 UID 不匹配，或机器人尚未连接")
        return result

    def song(self):
        result = self.checked_state()
        key = result.get("track")
        if not key:
            return {"key": None}
        source, link = result.get("source"), result.get("link")
        if key != self.last_track and link and audio_source(link) == source:
            entry = (source, link)
            if self.history[-1:] != [entry]:
                self.history.append(entry)
                self.history = self.history[-20:]
        self.last_track = key
        return {"key": key, "title": result.get("title") or "未知曲目", "source": source,
                "position": result["position"] / 1000, "duration": result["duration"] / 1000,
                "paused": result["paused"], "previous": len(self.history) > 1,
                "volume": result["volume"], "cover": result.get("cover"), "song_id": result.get("songId")}

    def state(self, read_queue=False):
        data = self.song()
        if "volume" not in data:
            data["volume"] = int(self.command("volume"))
        if read_queue and data.get("source") in ("yun", "bili"):
            source = data["source"]
            try:
                if source == "yun":
                    try:
                        page = self.queue_page(0)
                    except BotError:
                        data["queue"] = queue_value(source, self.command("yun.list"))
                    else:
                        data["queue"] = page["mode"], page["titles"], page["total"]
                        data["queue_revision"] = page["revision"]
                        if "ids" in page:
                            data["queue_ids"] = page["ids"]
                else:
                    data["queue"] = queue_value(source, self.command("bili.queue"))
            except (BotError, ValueError, TypeError, OSError):
                data["queue"] = None
        return data

    def queue_page(self, offset):
        return yun_queue_page(self.command("yun.panelqueue", offset), offset)

    def link(self, source, kind, url, action):
        if source not in ("yun", "bili") or audio_source(url) != source:
            raise BotError("链接和点歌音源不匹配")
        mode = ({"add": "add"} if source == "yun" else {"shuffle": "shuffle"}).get(action)
        if mode is None:
            mode = "list" if source == "bili" and kind == "collection" else "play"
        before = self.song().get("key")
        result = self.command(source + "." + mode, url, timeout=65)
        if isinstance(result, str) and any(word in result for word in ("失败", "未找到", "不可用", "无法", "为空")):
            raise BotError(re.sub(r"https?://\S+", "[链接]", result)[:118])
        if mode == "add":
            if result != "已添加到下一首播放":
                raise BotError("机器人未确认加入待播")
            return
        after = self.song()
        if not after.get("key") or after["key"] == before:
            raise BotError("机器人未确认切到请求的曲目")
        if after["paused"]:
            self.pause(after["key"], False)

    def seek(self, expected, second):
        result = self.command("ts6panel.seek", expected, second, timeout=12)
        if result == "changed":
            raise BotError("曲目已切换，请重新拖动")
        if result == "range":
            raise BotError("当前音轨不能跳到该位置")

    def pause(self, expected, paused):
        result = self.command("ts6panel.pause", expected, "true" if paused else "false")
        if result == "changed":
            raise BotError("曲目已切换，请重新操作")
        if json.loads(result).get("paused") is not paused:
            raise BotError("机器人未确认暂停状态")

    def adjust(self, percent):
        self.command("volume", percent)

    def change_mode(self, source, mode):
        code = mode if source == "yun" else ("seq", "random")[mode]
        result = self.command(source + ".mode", code)
        if result == "当前没有 Bilibili 列表":
            raise BotError("当前没有 B 站列表")

    def previous(self):
        if len(self.history) <= 1:
            raise BotError("没有上一首")
        source, link = self.history[-2]
        self.link(source, "song" if source == "yun" else "video", link, "play")
        self.history = self.history[:-2]
