"""HTTPS-facing MusicPanel gateway. The bot transport stays local."""

import argparse
from contextlib import closing
import hashlib
import hmac
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import ssl
import sys
import threading
import time

from musicpanel_protocol import BotError
from musicpanel_protocol.media import link_hint
from .bot import QUEUE_PAGE_SIZE, QUEUE_REVISION, SocketBot
from .metadata import Metadata, cover_url
from .roster import UID


TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
PROOF = re.compile(rf"([0-9a-f]{{32}})\.({UID.pattern})\.({UID.pattern})\.({UID.pattern})\.([1-9][0-9]{{0,19}})\.([0-9]{{10}})\.([01])\.([0-9a-f]{{64}})")
READ = {"status", "state", "details", "queue"}


class Rejected(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


ACCESS_SECONDS = 900
DEVICE_SECONDS = 30 * 86400


class Grants:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path, timeout=2)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""CREATE TABLE IF NOT EXISTS grants (
               grant_id TEXT PRIMARY KEY, digest BLOB UNIQUE, uid TEXT NOT NULL,
               controls INTEGER NOT NULL, expires INTEGER NOT NULL, channel TEXT
            )""")
            if not any(column[1] == "channel" for column in conn.execute("PRAGMA table_info(grants)")):
                conn.execute("ALTER TABLE grants ADD COLUMN channel TEXT")
            conn.execute("""CREATE TABLE IF NOT EXISTS redeemed_proofs (
                digest BLOB PRIMARY KEY, expires INTEGER NOT NULL
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS devices (
                grant_id TEXT PRIMARY KEY, digest BLOB UNIQUE NOT NULL, previous BLOB UNIQUE, retry_until INTEGER,
                uid TEXT NOT NULL, controls INTEGER NOT NULL, expires INTEGER NOT NULL
            )""")

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode("ascii")).digest()

    def revoke(self, grant_id):
        with closing(sqlite3.connect(self.path, timeout=2)) as conn, conn:
            grants = conn.execute("DELETE FROM grants WHERE grant_id = ?", (grant_id,)).rowcount
            devices = conn.execute("DELETE FROM devices WHERE grant_id = ?", (grant_id,)).rowcount
            return bool(grants or devices)

    def devices(self):
        with closing(sqlite3.connect(self.path, timeout=2)) as conn:
            return conn.execute("SELECT grant_id, uid, expires FROM devices WHERE expires>? ORDER BY expires",
                                (int(time.time()),)).fetchall()

    def verify(self, header):
        prefix = "Bearer "
        if not header.startswith(prefix) or not TOKEN.fullmatch(header[len(prefix):]):
            raise Rejected(401, "unauthorized")
        with closing(sqlite3.connect(self.path, timeout=2)) as conn:
            grant = conn.execute("SELECT uid, controls, channel FROM grants WHERE digest = ? AND expires > ?",
                                 (self.digest(header[len(prefix):]), int(time.time()))).fetchone()
        if not grant:
            raise Rejected(401, "unauthorized")
        return grant

    def redeem_proof(self, nonce, uid, controls, channel, now, device=None):
        token = secrets.token_urlsafe(32)
        grant_id = secrets.token_hex(8)
        try:
            with closing(sqlite3.connect(self.path, timeout=2)) as conn, conn:
                conn.execute("DELETE FROM redeemed_proofs WHERE expires <= ?", (now,))
                conn.execute("DELETE FROM grants WHERE expires <= ?", (now,))
                conn.execute("INSERT INTO redeemed_proofs VALUES (?, ?)", (self.digest(nonce + uid), now + 120))
                if device:
                    conn.execute("DELETE FROM devices WHERE expires <= ?", (now,))
                    conn.execute("INSERT INTO devices VALUES (?, ?, NULL, NULL, ?, ?, ?)",
                                 (grant_id, self.digest(device), uid, int(controls), now + DEVICE_SECONDS))
                conn.execute("INSERT INTO grants (grant_id, digest, uid, controls, expires, channel) VALUES (?, ?, ?, ?, ?, ?)",
                             (grant_id, self.digest(token), uid, int(controls), now + ACCESS_SECONDS, channel))
        except sqlite3.IntegrityError as error:
            raise Rejected(401, "invalid_proof") from error
        return token

    @staticmethod
    def _device(conn, old, new, now):
        # A lost reply can only be retried with the exact pending replacement.
        return conn.execute("""SELECT grant_id, uid, controls, expires FROM devices WHERE expires>? AND
                            (digest=? OR (previous=? AND digest=? AND retry_until>?))""",
                            (now, old, old, new, now)).fetchone()

    def resume(self, current, replacement, authorize):
        old, new = self.digest(current), self.digest(replacement)
        with closing(sqlite3.connect(self.path, timeout=2)) as conn, conn:
            row = self._device(conn, old, new, int(time.time()))
            if not row:
                raise Rejected(401, "device_expired")
            grant_id, uid, ceiling, expires = row
            channel, allowed = authorize(uid)
            if not channel:
                raise Rejected(403, "different_channel")
            now = int(time.time())
            token = secrets.token_urlsafe(32)
            conn.execute("BEGIN IMMEDIATE")
            if self._device(conn, old, new, now) != row:
                raise Rejected(401, "device_expired")
            try:
                conn.execute("UPDATE devices SET previous=digest, digest=?, retry_until=? WHERE grant_id=? AND digest=?",
                             (new, now + 120, grant_id, old))
                conn.execute("REPLACE INTO grants (grant_id, digest, uid, controls, expires, channel) VALUES (?, ?, ?, ?, ?, ?)",
                             (grant_id, self.digest(token), uid, int(bool(ceiling and allowed)),
                              min(expires, now + ACCESS_SECONDS), channel))
            except sqlite3.IntegrityError as error:
                raise Rejected(400, "invalid") from error
        return token


class Gateway:
    def __init__(self, grants, bot, metadata, pair_secret):
        self.grants = grants
        self.bot = bot
        self.metadata = metadata
        self.track_secret = secrets.token_bytes(32)
        self.bot_lock = threading.Lock()
        if not isinstance(pair_secret, str) or not re.fullmatch("[0-9a-f]{64}", pair_secret):
            raise ValueError("Invalid automatic pairing key")
        self.pair_secret = pair_secret.encode("ascii")

    def auto_pair(self, body):
        value = body.get("proof")
        device = body.get("device")
        if set(body) not in ({"proof"}, {"proof", "device"}) or ("device" in body and
                (not isinstance(device, str) or not TOKEN.fullmatch(device))):
            raise Rejected(400, "invalid")
        match = PROOF.fullmatch(value) if isinstance(value, str) else None
        if not match:
            raise Rejected(400, "invalid")
        nonce, uid, bot_uid, server_uid, channel, stamp, scope, signature = match.groups()
        now = int(time.time())
        expected = hmac.new(self.pair_secret, ("mp6-pair\n" + value.rsplit(".", 1)[0]).encode("ascii"),
                            hashlib.sha256).hexdigest()
        if (bot_uid != self.bot.config["bot_uid"] or server_uid != self.bot.config["server_uid"]
                or not -5 <= now - int(stamp) <= 45
                or not hmac.compare_digest(expected, signature)):
            raise Rejected(401, "invalid_proof")
        observed, controls = self.bot.session_scope(uid) if device else (self.bot.shared_channel(uid), True)
        if observed != channel:
            raise Rejected(403, "different_channel")
        return {"token": self.grants.redeem_proof(nonce, uid, scope == "1" and controls, channel, now, device)}

    def resume(self, body):
        current, replacement = body.get("device"), body.get("replacement")
        if (set(body) != {"device", "replacement"} or current == replacement or any(
                not isinstance(value, str) or not TOKEN.fullmatch(value) for value in (current, replacement))):
            raise Rejected(400, "invalid")
        return {"token": self.grants.resume(current, replacement, self.bot.session_scope)}

    def present(self, uid, channel):
        current = self.bot.shared_channel(uid)
        return bool(current and (channel is None or channel == current))

    def track_id(self, key):
        if not key:
            return None
        value = json.dumps(key, ensure_ascii=False, separators=(",", ":")).encode()
        return hmac.new(self.track_secret, value, hashlib.sha256).hexdigest()[:32]

    def dispatch(self, route, auth, body):
        if route == "auto-pair":
            return self.auto_pair(body)
        if route == "resume":
            return self.resume(body)
        uid, controls, channel = self.grants.verify(auth)
        if route not in READ and not controls:
            raise Rejected(403, "read_only")
        with self.bot.caller(uid, channel):
            return self.authorized(route, auth, body, uid, controls, channel)

    def authorized(self, route, auth, body, uid, controls, channel):
        ready = self.present(uid, channel)
        if route == "status":
            if body:
                raise Rejected(400, "invalid")
            return {"ready": ready, "control": bool(controls)}
        if not ready:
            raise Rejected(403, "different_channel")
        if route == "details":
            return self.details(auth, body)
        if not self.bot_lock.acquire(blocking=False):
            raise Rejected(409, "busy")
        try:
            if route == "state":
                if set(body) != {"queue"} or type(body["queue"]) is not bool:
                    raise Rejected(400, "invalid")
                data = self.bot.state(body["queue"])
                data["cover_available"] = bool(cover_url(data.get("source"), data.pop("cover", None)))
                data["lyrics_available"] = bool(data.pop("song_id", None) and data.get("source") == "yun"
                                                and self.metadata.lyrics_api)
                return {**data, "key": self.track_id(data.get("key")), "control": bool(controls)}
            if route == "queue":
                return self.queue_page(body)
            if route == "queue-edit":
                self.queue_edit(body)
                return {"ok": True}
            self.bot.checked_state()
            self.action(route, body)
            return {"ok": True}
        finally:
            self.bot_lock.release()

    def queue_page(self, body):
        offset, revision = body.get("offset"), body.get("revision")
        if (set(body) != {"offset", "revision"} or type(offset) is not int
                or not 0 < offset < 2**31 or offset % QUEUE_PAGE_SIZE
                or not isinstance(revision, str) or not QUEUE_REVISION.fullmatch(revision)):
            raise Rejected(400, "invalid")
        if self.bot.song().get("source") != "yun":
            raise Rejected(409, "queue_changed")
        page = self.bot.queue_page(offset)
        if page["revision"] != revision:
            raise Rejected(409, "queue_changed")
        return page

    def queue_edit(self, body):
        action, revision, entry = (body.get(name) for name in ("action", "revision", "entry"))
        if (set(body) != {"action", "revision", "entry"} or action not in ("next", "remove")
                or not all(isinstance(value, str) and QUEUE_REVISION.fullmatch(value) for value in (revision, entry))):
            raise Rejected(400, "invalid")
        if self.bot.song().get("source") != "yun":
            raise Rejected(409, "queue_changed")
        result = self.bot.command("yun.paneledit", action, revision, entry)
        if result == "queue_changed":
            raise Rejected(409, "queue_changed")
        if result != "ok":
            raise BotError("机器人未确认待播修改")

    def details(self, auth, body):
        if (set(body) != {"key", "cover", "lyrics"} or not isinstance(body["key"], str)
                or not re.fullmatch("[a-f0-9]{32}", body["key"])
                or any(type(body[field]) is not bool for field in ("cover", "lyrics"))):
            raise Rejected(400, "invalid")

        def current():
            if not self.bot_lock.acquire(blocking=False):
                raise Rejected(409, "busy")
            try:
                song = self.bot.song()
                if self.track_id(song.get("key")) != body["key"]:
                    raise Rejected(409, "track_changed")
                return song
            finally:
                self.bot_lock.release()

        track = current()
        details = self.metadata.details(track, body["cover"], body["lyrics"])
        uid, _, channel = self.grants.verify(auth)
        if not self.present(uid, channel):
            raise Rejected(403, "different_channel")
        current()
        return {"key": body["key"], **details}

    def action(self, route, data):
        def exact(*names):
            if set(data) != set(names):
                raise Rejected(400, "invalid")

        def number(name, maximum):
            value = data[name]
            if type(value) is not int or not 0 <= value <= maximum:
                raise Rejected(400, "invalid")
            return value

        if route == "request":
            exact("url", "action")
            hint = link_hint(data["url"]) if isinstance(data["url"], str) else None
            if not hint or data["action"] not in ("play", "add", "shuffle"):
                raise Rejected(400, "invalid_link")
            source, kind, item = hint
            action = data["action"]
            if ((action == "add" and (source, kind) != ("yun", "song")) or
                    (action == "shuffle" and (source, kind) != ("bili", "collection"))):
                raise Rejected(400, "invalid_link")
            link = f"https://music.163.com/{kind}?id={item}" if source == "yun" else data["url"].strip()
            if action == "add" and self.bot.song().get("source") != "yun":
                raise Rejected(409, "track_changed")
            self.bot.link(source, kind, link, action)
        elif route == "seek":
            exact("key", "second")
            second = number("second", 86400)
            song = self.bot.song()
            if not song.get("key") or self.track_id(song["key"]) != data["key"]:
                raise Rejected(409, "track_changed")
            self.bot.seek(song["key"], second)
        elif route == "volume":
            exact("value")
            self.bot.adjust(number("value", 100))
        elif route == "mode":
            exact("source", "value")
            source = data["source"]
            if source not in ("yun", "bili") or self.bot.song().get("source") != source:
                raise Rejected(409, "track_changed")
            self.bot.change_mode(source, number("value", 3 if source == "yun" else 1))
        elif route == "next":
            exact("source")
            source = data["source"]
            if source not in ("yun", "bili") or self.bot.song().get("source") != source:
                raise Rejected(409, "track_changed")
            result = self.bot.command(source + ".next", timeout=65)
            if isinstance(result, str) and any(word in result for word in ("失败", "为空", "没有", "播完")):
                raise BotError("没有可播放的下一条")
        elif route == "pause":
            exact("key", "paused")
            if type(data["paused"]) is not bool:
                raise Rejected(400, "invalid")
            song = self.bot.song()
            key = self.track_id(song.get("key"))
            if not key or key != data["key"]:
                raise Rejected(409, "track_changed")
            self.bot.pause(song["key"], data["paused"])
        elif route == "previous":
            exact()
            self.bot.previous()
        else:
            raise Rejected(404, "unknown_route")


ROUTES = READ | {"auto-pair", "resume", "request", "seek", "volume", "mode", "next", "pause", "previous", "queue-edit"}


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(4)
        super().setup()

    def log_message(self, *_):
        pass

    def finish_json(self, status, value):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            route = self.path.removeprefix("/v1/")
            if self.path != "/v1/" + route or route not in ROUTES:
                raise Rejected(404, "unknown_route")
            if self.headers.get("Content-Type") != "application/json" or self.headers.get("Transfer-Encoding"):
                raise Rejected(400, "invalid")
            length = int(self.headers.get("Content-Length", "-1"))
            if not 2 <= length <= 2048:
                raise Rejected(413, "invalid")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise Rejected(400, "invalid")
            payload = self.server.gateway.dispatch(route, self.headers.get("Authorization", ""), body)
        except Rejected as err:
            return self.finish_json(err.status, {"error": err.code})
        except BotError as err:
            return self.finish_json(409, {"error": "robot", "message": str(err)[:120]})
        except (ValueError, UnicodeError):
            return self.finish_json(400, {"error": "invalid"})
        except (OSError, HTTPException, sqlite3.Error) as err:
            print(f"MusicPanel gateway: {route} unavailable ({type(err).__name__})", file=sys.stderr, flush=True)
            return self.finish_json(503, {"error": "unavailable"})
        self.finish_json(200, payload)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, gateway, tls=None):
        self.gateway = gateway
        self.slots = threading.BoundedSemaphore(12)
        self.tls = tls
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, Handler)

    def server_bind(self):
        if self.address_family == socket.AF_INET6 and self.server_address[0] == "::" and socket.has_dualstack_ipv6():
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            if self.tls is not None:
                request.settimeout(4)
                try:
                    request = self.tls.wrap_socket(request, server_side=True)
                except OSError:
                    request.close()
                    return
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--config", type=Path, required=True)
    serve.add_argument("--port", type=int, default=18063)
    revoke = commands.add_parser("revoke")
    revoke.add_argument("grant_id")
    commands.add_parser("devices")
    args = parser.parse_args()
    grants = Grants(args.db)
    if args.command == "serve":
        cfg = json.loads(args.config.read_text(encoding="utf-8"))
        secret = cfg.get("pair_secret")
        bot = SocketBot(cfg["bridge"], secret)
        if not UID.fullmatch(bot.bot_uid or "") or not UID.fullmatch(bot.config.get("server_uid", "")):
            raise ValueError("The local MusicPanel registration is incomplete; run the installer again")
        gateway = Gateway(grants, bot, Metadata(cfg.get("lyrics_api")), secret)
        tls = None
        address = "127.0.0.1"
        if "tls" in cfg:
            files = cfg["tls"]
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.minimum_version = ssl.TLSVersion.TLSv1_2
            tls.load_cert_chain(files["cert"], files["key"])
            address = files.get("bind", "::" if socket.has_dualstack_ipv6() else "0.0.0.0")
            socket.inet_pton(socket.AF_INET6 if ":" in address else socket.AF_INET, address)
        # Plain HTTP remains loopback-only when no TLS certificate is configured.
        with Server((address, args.port), gateway, tls) as server:
            server.serve_forever()
    elif args.command == "devices":
        for grant_id, uid, expires in grants.devices():
            print(grant_id, uid, time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(expires)))
    else:
        print("Revoked" if grants.revoke(args.grant_id) else "Grant not found")


if __name__ == "__main__":
    main()
