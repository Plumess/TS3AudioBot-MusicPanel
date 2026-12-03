"""Discover and pair through TeamSpeak 6's authorized loopback Remote Apps connection."""

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import re
import secrets
import threading
import time
from typing import Optional

from websockets.legacy.client import connect
from websockets.exceptions import WebSocketException

from musicpanel_protocol import BotError
from musicpanel_protocol.pairing import SECRET, gateway_url
from .gateway_client import DeviceExpired, RemoteBot, exchange_proof, resume_device


ENDPOINT = "ws://127.0.0.1:5899"
IDENTIFIER = "io.github.plumess.musicpanel"
UID = r"[A-Za-z0-9+/]{27}="
ANNOUNCEMENT = re.compile(rf"MusicPanel-TS6-v([12])[ \t]+({UID})[ \t]+({UID})[ \t]+(https://\S+)"
                          r"(?:[ \t]+([a-f0-9]{64}))?")
REPLY = re.compile(rf"mp6 proof ([0-9a-f]{{32}})\.({UID})\.({UID})\.({UID})\.([1-9][0-9]{{0,19}})\.[0-9]{{10}}\.[01]\.[0-9a-f]{{64}}")
KEY = re.compile(r"[A-Za-z0-9-]{8,128}")
RENEW_AT = 840
DEVICE_LIMIT = 16
REFRESH_EVENTS = {
    "clientMoved", "clientLeftView", "clientEnteredView", "connectStatusChanged",
    "connectionStatusChanged", "currentConnectionChanged", "currentConnectionIdChanged",
    "serverPropertiesUpdated", "channelsSubscribed",
}
ACTIONS = {"state", "queue_page", "queue_edit", "command", "link", "seek", "pause", "details", "adjust",
           "change_mode", "previous"}


@dataclass(frozen=True)
class Binding:
    connection: int
    server: str
    channel: str
    me: int
    uid: str
    bot: int
    bot_uid: str
    origin: str
    pin: Optional[str]
    device_key: str


def client_id(value):
    return type(value) is int and 0 < value <= 65535


def connections(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("connections"), list):
        return []
    live = []
    for conn in payload["connections"]:
        if not isinstance(conn, dict) or type(conn.get("id")) is not int or not client_id(conn.get("clientId")):
            continue
        if not isinstance(conn.get("properties"), dict) or not isinstance(conn.get("clientInfos"), list):
            continue
        clients = [c for c in conn["clientInfos"] if isinstance(c, dict) and client_id(c.get("id"))
                   and isinstance(c.get("properties"), dict)]
        me = next((c for c in clients if c["id"] == conn["clientId"]), None)
        if me:
            live.append((conn, clients, me))
    return live


def connection_key(conn):
    uid = conn["properties"].get("uniqueIdentifier")
    # TS6 can report a different identifier from the TS3 ServerQuery UID.
    return (conn["id"], uid) if isinstance(uid, str) and re.fullmatch(r"[A-Za-z0-9+/_=-]{16,128}", uid) else None


def choose(payload, preferred=None):
    """Prefer an explicit selection or a live connection reported active by TS6."""
    live = connections(payload)
    if not live:
        return None, "等待连接 TeamSpeak 服务器"
    if preferred is None:
        current = [item for item in live if item[0]["id"] == payload.get("currentConnectionId")]
    else:
        current = [item for item in live if connection_key(item[0]) == preferred]
    if len(current) == 1:
        conn, clients, me = current[0]
    elif len(live) == 1:
        conn, clients, me = live[0]
    else:
        return None, "请选择要控制的服务器"
    own_uid = me["properties"].get("uniqueIdentifier", "")
    channel = me.get("channelId")
    if (not isinstance(own_uid, str) or not re.fullmatch(UID, own_uid)
            or not isinstance(channel, str) or not channel.isdecimal() or channel == "0"):
        return None, "等待 TeamSpeak 同步当前频道"
    properties = conn["properties"]
    identity = connection_key(conn)
    if not identity:
        return None, "等待 TeamSpeak 同步服务器身份"
    message = properties.get("hostMessage")
    if properties.get("hostMessageMode") != 0 or not isinstance(message, str) or len(message) > 8192:
        return None, "当前服务器未启用 MusicPanel"
    bindings = set()
    for line in message.splitlines():
        marker = ANNOUNCEMENT.fullmatch(line.strip())
        if not marker:
            continue
        version, server, bot_uid, origin, pin = marker.groups()
        if (version == "2") != (pin is not None):
            continue
        try:
            gateway_url(origin)
        except ValueError:
            continue
        for bot in clients:
            if (bot["id"] != me["id"] and bot.get("channelId") == channel
                    and bot["properties"].get("uniqueIdentifier") == bot_uid):
                scope = [identity[1], server, own_uid, bot_uid, origin.rstrip("/"), pin]
                device_key = hashlib.sha256(json.dumps(scope, separators=(",", ":")).encode()).hexdigest()
                bindings.add(Binding(conn["id"], server, channel, me["id"], own_uid,
                                     bot["id"], bot_uid, origin.rstrip("/"), pin, device_key))
    if len(bindings) > 1:
        return None, "当前频道登记了多个 MusicPanel 机器人"
    return (bindings.pop(), "") if bindings else (None, "等待进入支持 MusicPanel 的机器人频道")


def proof_from(item, binding, nonce):
    if item.get("type") != "textMessage" or not isinstance(item.get("payload"), dict):
        return None
    data = item["payload"]
    sender = data.get("invoker")
    if (data.get("connectionId") != binding.connection or data.get("targetMode") != 1
            or data.get("targetId") != binding.me or not isinstance(sender, dict)
            or sender.get("id") != binding.bot or sender.get("uid") != binding.bot_uid):
        return None
    text = data.get("message")
    match = REPLY.fullmatch(text) if isinstance(text, str) else None
    expected = (nonce, binding.uid, binding.bot_uid, binding.server, binding.channel)
    return text[10:] if match and match.groups() == expected else None


async def send(ws, kind, payload):
    await ws.send(json.dumps({"type": kind, "payload": payload}, separators=(",", ":")))


async def receive(ws):
    item = json.loads(await ws.recv())
    if not isinstance(item, dict):
        raise ValueError("Remote Apps returned an unexpected frame")
    return item


async def auth(ws, key, timeout):
    await send(ws, "auth", {
        "identifier": IDENTIFIER, "version": "1", "name": "MusicPanel",
        "description": "Identify your current voice channel and pair with its music bot.",
        "content": {"apiKey": key},
    })
    deadline = time.monotonic() + timeout
    while True:
        item = await asyncio.wait_for(receive(ws), max(.01, deadline - time.monotonic()))
        if item.get("type") == "auth":
            return item.get("status", {}).get("code"), item.get("payload") or {}
        if time.monotonic() >= deadline:
            raise asyncio.TimeoutError()


async def snapshot(key):
    async with connect(ENDPOINT, open_timeout=2, close_timeout=.3, max_size=4 * 1024**2) as ws:
        code, payload = await auth(ws, key, 2)
        if code != 0:
            raise ValueError("TeamSpeak revoked Remote Apps authorization")
        return payload


class AutoBot:
    def __init__(self, load, save):
        self.stop = threading.Event()
        self.retry = threading.Event()
        self.status_error = "正在连接 TeamSpeak 6…"
        self.bot = None
        self.generation = 0
        self.servers = ()
        self.preferred = None
        self.scoped = threading.local()
        self.devices = {}
        self.chat_at = {}
        self.load, self.save = load, save
        threading.Thread(target=self.run, daemon=True, name="musicpanel-remote-apps").start()

    def drop(self):
        self.generation += 1
        old, self.bot = self.bot, None
        if old:
            old.stop.set()

    def attach(self, binding, token):
        old, self.bot = self.bot, RemoteBot(binding.origin, token, binding.pin)
        if old:
            old.stop.set()
        self.generation += 1

    def remember(self, key, record):
        table = dict(self.devices)
        table.pop(key, None)
        if record:
            table[key] = record
        table = dict(list(table.items())[-DEVICE_LIMIT:])
        self.save({"key": self.key, "devices": table})
        self.devices = table

    def restore_devices(self, stored):
        table = stored.get("devices") if isinstance(stored, dict) else None
        if not isinstance(table, dict):
            return {}
        return {key: record for key, record in list(table.items())[-DEVICE_LIMIT:]
                if re.fullmatch("[a-f0-9]{64}", key) and isinstance(record, dict)
                and isinstance(record.get("device"), str) and SECRET.fullmatch(record["device"])
                and ("pending" not in record or isinstance(record["pending"], str) and SECRET.fullmatch(record["pending"]))}

    async def resume(self, binding):
        key = binding.device_key
        record = self.devices[key]
        current, replacement = record["device"], record.get("pending")
        if replacement is None:
            replacement = secrets.token_urlsafe(32)
            self.remember(key, {"device": current, "pending": replacement})
        try:
            token = await asyncio.to_thread(resume_device, binding.origin, binding.pin, current, replacement)
        except DeviceExpired:
            if "pending" not in record:
                raise
            # A process may have stopped after the gateway accepted the previous rotation.
            current, replacement = replacement, secrets.token_urlsafe(32)
            self.remember(key, {"device": current, "pending": replacement})
            token = await asyncio.to_thread(resume_device, binding.origin, binding.pin, current, replacement)
        self.remember(key, {"device": replacement})
        return token

    def allowed(self):
        bot = self.bot
        return bool(not self.stop.is_set() and bot and bot.allowed())

    def select_server(self, key):
        if key != self.preferred:
            self.preferred = key
            self.retry.set()
            self.drop()

    def identify(self, payload):
        options = []
        for conn, _, _ in connections(payload):
            key = connection_key(conn)
            if key is None:
                continue
            name = conn["properties"].get("name")
            name = " ".join(name.split())[:100] if isinstance(name, str) else ""
            options.append((key, name or f"服务器 {key[0]}"))
        self.servers = tuple(options)
        if self.preferred is not None and all(key != self.preferred for key, _ in options):
            self.preferred = None
        return choose(payload, self.preferred)

    def scope(self):
        return self.using(self.bot)

    @contextmanager
    def using(self, bot):
        self.scoped.bot = bot
        try:
            yield
        finally:
            del self.scoped.bot

    def __getattr__(self, name):
        if name not in ACTIONS:
            raise AttributeError(name)
        bot = getattr(self.scoped, "bot", self.bot)
        if not bot:
            def unavailable(*_args, **_kwargs):
                raise BotError("尚未和当前频道的音乐机器人连接")
            return unavailable
        return getattr(bot, name)

    def run(self):
        try:
            stored = self.load()
        except (OSError, ValueError):
            stored = None
        key = stored.get("key", "") if isinstance(stored, dict) else ""
        self.devices = self.restore_devices(stored)
        self.key = key if isinstance(key, str) and KEY.fullmatch(key) else ""
        try:
            asyncio.run(self.watch())
        finally:
            self.drop()

    async def watch(self):
        while not self.stop.is_set():
            try:
                async with connect(ENDPOINT, open_timeout=2, close_timeout=.3, max_size=4 * 1024**2) as ws:
                    self.status_error = "请在 TeamSpeak 6 允许 MusicPanel 访问远程应用"
                    code, payload = await auth(ws, self.key, 50 if not self.key else 4)
                    if code != 0:
                        self.key = ""
                        self.status_error = "未获得 TeamSpeak 授权，可在设置中重试"
                        while not (self.stop.is_set() or self.retry.is_set()):
                            await asyncio.sleep(.2)
                        self.retry.clear()
                        continue
                    fresh = payload.get("apiKey") or self.key
                    if not isinstance(fresh, str) or not KEY.fullmatch(fresh):
                        raise ValueError("Invalid Remote Apps key")
                    if fresh != self.key:
                        self.key = fresh
                        self.save({"key": fresh, "devices": self.devices})
                    await self.follow(ws, payload)
            except (OSError, asyncio.TimeoutError, WebSocketException, ValueError):
                self.status_error = "请启动 TeamSpeak 6，并启用远程应用（本机默认端口 5899）"
                self.servers = ()
            finally:
                self.drop()
            for _ in range(12):
                if self.stop.is_set() or self.retry.is_set():
                    self.retry.clear()
                    break
                await asyncio.sleep(.2)

    async def follow(self, ws, payload):
        binding, reason = self.identify(payload)
        refresh_at = time.monotonic() + 1.5
        nonce, waiting_until, next_resume, renew_at = None, 0, 0, 0
        asked = False
        while not self.stop.is_set() and not self.retry.is_set():
            now = time.monotonic()
            if now >= refresh_at:
                target, reason = self.identify(await snapshot(self.key))
                if target != binding:
                    self.drop()
                    binding, nonce, asked, next_resume = target, None, False, 0
                refresh_at = time.monotonic() + 1.5
            if not binding:
                self.status_error = reason
            else:
                device_key = binding.device_key
                if (device_key in self.devices and now >= next_resume
                        and (not self.bot or self.bot.session_expired or now >= renew_at)):
                    next_resume = now + 5
                    try:
                        token = await self.resume(binding)
                    except DeviceExpired:
                        self.drop()
                        self.remember(device_key, None)
                        asked = False
                    except (BotError, OSError) as error:
                        self.status_error = str(error) if isinstance(error, BotError) else "本机无法保存设备授权"
                    else:
                        target, reason = self.identify(await snapshot(self.key))
                        if self.stop.is_set() or self.retry.is_set():
                            return
                        if target != binding:
                            self.drop()
                            binding, nonce, asked, next_resume = target, None, False, 0
                            continue
                        self.attach(binding, token)
                        renew_at = time.monotonic() + RENEW_AT
                elif self.bot:
                    self.status_error = self.bot.status_error
                if not self.bot and device_key not in self.devices and not asked:
                    chat_key = device_key
                    if now >= self.chat_at.get(chat_key, 0):
                        self.chat_at = {key: until for key, until in self.chat_at.items() if until > now}
                        self.chat_at[chat_key] = now + 30
                        nonce, waiting_until, asked = secrets.token_hex(16), now + 8, True
                        await send(ws, "sendTextMessage", {"connectionId": binding.connection, "targetId": binding.bot,
                                   "targetMode": 1, "message": "mp6 join " + nonce})
                        self.status_error = "正在与频道里的 MusicPanel 机器人连接…"
            try:
                item = await asyncio.wait_for(receive(ws), .25)
            except asyncio.TimeoutError:
                if nonce and now >= waiting_until:
                    nonce = None
                    self.status_error = "机器人未确认连接，请检查权限后重试"
                continue
            if item.get("type") in REFRESH_EVENTS:
                refresh_at = min(refresh_at, time.monotonic() + .15)
            proof = proof_from(item, binding, nonce) if binding and nonce and not self.bot else None
            if proof:
                nonce = None
                target, reason = self.identify(await snapshot(self.key))
                if target != binding:
                    self.drop()
                    binding, asked, next_resume = target, False, 0
                    continue
                try:
                    device = secrets.token_urlsafe(32)
                    token = await asyncio.to_thread(exchange_proof, binding.origin, proof, binding.pin, device)
                    self.remember(binding.device_key, {"device": device})
                except BotError as error:
                    self.status_error = str(error)
                except OSError:
                    self.status_error = "本机无法保存设备授权"
                except ValueError:
                    self.status_error = "服务器的 MusicPanel 登记格式无效"
                else:
                    target, reason = self.identify(await snapshot(self.key))
                    if target != binding or self.stop.is_set() or self.retry.is_set():
                        self.drop()
                        binding, asked, next_resume = target, False, 0
                        continue
                    self.attach(binding, token)
                    renew_at = time.monotonic() + RENEW_AT
