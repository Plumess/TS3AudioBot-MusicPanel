"""Shared gateway transport for Linux and Windows."""

from http.client import HTTPException
import json
from ssl import SSLCertVerificationError
import threading
import time

from musicpanel_protocol import BotError
from musicpanel_protocol.pairing import SECRET, gateway_connection, gateway_route, gateway_url


JSON_HEADERS = {"Content-Type": "application/json", "Connection": "close"}


class DeviceExpired(BotError):
    pass


class QueueChanged(BotError):
    pass


def exchange_proof(origin, proof, pin=None, device=None):
    data = {"proof": proof}
    if device is not None:
        data["device"] = device
    return session_token(origin, pin, "auto-pair", data)


def resume_device(origin, pin, device, replacement):
    return session_token(origin, pin, "resume", {"device": device, "replacement": replacement})


def session_token(origin, pin, route, data):
    url = gateway_url(origin)
    connection = gateway_connection(url, pin, timeout=6)
    try:
        connection.request("POST", gateway_route(url, route), body=json.dumps(data).encode(),
                           headers=JSON_HEADERS)
        response = connection.getresponse()
        result = json.loads(response.read(4096))
        error = result.get("error") if isinstance(result, dict) else None
        if response.status == 401 and error == "device_expired":
            raise DeviceExpired("设备授权已过期或被撤销")
        if response.status != 200:
            raise BotError(MESSAGES.get(error, "自动连接被服务器拒绝"))
        token = result.get("token") if isinstance(result, dict) else None
        if not isinstance(token, str) or not SECRET.fullmatch(token):
            raise BotError("网关没有返回有效的连接凭据")
        return token
    except SSLCertVerificationError as error:
        raise BotError("网关证书不匹配，请联系服务器管理员") from error
    except (OSError, ValueError, HTTPException) as error:
        raise BotError("无法通过 HTTPS 连接配对网关") from error
    finally:
        connection.close()


MESSAGES = {
    "unauthorized": "授权已过期或已撤销",
    "different_channel": "你和机器人不在同一频道",
    "read_only": "当前授权只能查看",
    "invalid_link": "当前操作不支持这个链接",
    "track_changed": "当前曲目已变化，请重新操作",
    "queue_changed": "播放列表已更新，请重新选择曲目",
    "busy": "机器人正在处理上一条命令",
    "unavailable": "网关或机器人暂时不可用",
    "invalid": "请求参数无效",
}


class RemoteBot:
    def __init__(self, endpoint, token, pin=None):
        if not SECRET.fullmatch(token):
            raise ValueError("Invalid MusicPanel access token")
        self.endpoint = gateway_url(endpoint)
        self.token = token
        self.pin = pin
        self.stop = threading.Event()
        self.ready_until = 0.0
        self.controls = False
        self.session_expired = False
        self.status_error = None
        threading.Thread(target=self.watch, daemon=True, name="musicpanel-presence").start()

    def call(self, route, data, timeout=5):
        connection = gateway_connection(self.endpoint, self.pin, timeout)
        try:
            connection.request("POST", gateway_route(self.endpoint, route), body=json.dumps(data, ensure_ascii=False).encode(),
                               headers={**JSON_HEADERS, "Authorization": "Bearer " + self.token})
            response = connection.getresponse()
            result = json.loads(response.read((512 if route == "details" else 96) * 1024))
        except SSLCertVerificationError as exc:
            self.ready_until = 0.0
            raise BotError("网关证书不匹配，请联系服务器管理员") from exc
        except (OSError, ValueError, HTTPException) as exc:
            raise BotError("网关不可达或返回了无效数据") from exc
        finally:
            connection.close()
        if not isinstance(result, dict):
            raise BotError("网关返回了无效数据")
        if response.status != 200:
            if response.status == 401 and result.get("error") == "unauthorized":
                self.session_expired = True
            if response.status in (401, 403) and result.get("error") != "read_only":
                self.ready_until = 0.0
            code = result.get("error")
            info = result.get("message") if code == "robot" else None
            if code == "queue_changed":
                raise QueueChanged(MESSAGES[code])
            raise BotError(info or MESSAGES.get(code, "网关拒绝了请求"))
        return result

    def watch(self):
        while not self.stop.is_set():
            try:
                status = self.call("status", {}, timeout=3)
                self.controls = status.get("control") is True
                self.ready_until = time.monotonic() + 2.7 if status.get("ready") is True else 0.0
                self.status_error = None
            except BotError as error:
                self.ready_until = 0.0
                self.status_error = str(error)
            self.stop.wait(1)

    def allowed(self):
        return not self.stop.is_set() and time.monotonic() < self.ready_until

    def action(self, route, data=None, timeout=12):
        if not self.allowed():
            raise BotError("尚未和音乐机器人同频道")
        return self.call(route, data or {}, timeout)

    def state(self, read_queue=False):
        return self.action("state", {"queue": read_queue})

    def queue_page(self, offset, revision):
        return self.action("queue", {"offset": offset, "revision": revision})

    def queue_edit(self, action, revision, entry):
        return self.action("queue-edit", {"action": action, "revision": revision, "entry": entry})

    def command(self, name, timeout=12):
        if name in ("yun.next", "bili.next"):
            return self.action("next", {"source": name.split(".")[0]}, timeout)
        raise ValueError("Unsupported client command")

    def link(self, source, kind, url, action):
        self.action("request", {"url": url, "action": action}, timeout=75)

    def seek(self, expected, second):
        self.action("seek", {"key": expected, "second": second})

    def pause(self, expected, paused):
        self.action("pause", {"key": expected, "paused": paused})

    def details(self, expected, cover, lyrics):
        return self.action("details", {"key": expected, "cover": cover, "lyrics": lyrics}, timeout=10)

    def adjust(self, percent):
        self.action("volume", {"value": percent})

    def change_mode(self, source, mode):
        self.action("mode", {"source": source, "value": mode})

    def previous(self):
        self.action("previous", timeout=75)
