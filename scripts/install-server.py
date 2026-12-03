#!/usr/bin/env python3
"""Install MusicPanel for TS3, TS6, or both on an existing Linux server."""

import argparse
from base64 import b64encode
from copy import deepcopy
from getpass import getpass
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import time
from tempfile import NamedTemporaryFile, TemporaryDirectory, mkdtemp
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener, urlopen
from zipfile import BadZipFile, ZipFile

try:
    import tomllib
except ImportError:
    sys.exit("需要 Python 3.11 或以上，请用 python3.11（或更新版本）运行。")


REPO = "Plumess/TS3AudioBot-MusicPanel"
API = f"https://api.github.com/repos/{REPO}/releases"
MODULE = {"ts3": "MusicSeekStock.dll", "ts6": "MusicPanelGateway.dll"}
MODES = (*MODULE, "all")
GATEWAY = "MusicPanel-TS6-Gateway.zip"
SOURCE_RIGHTS = {
    "yun": ("play", "add", "next", "list", "mode"),
    "bili": ("play", "list", "shuffle", "next", "queue", "mode"),
}
UID = r"[A-Za-z0-9+/]{27}="
GATEWAY_FILES = {
    "gateway/gateway.sh", "LICENSE",
    *("gateway/musicpanel_gateway/" + name + ".py" for name in ("bot", "gateway", "metadata", "roster")),
    *("protocol/musicpanel_protocol/" + name + ".py" for name in ("__init__", "media", "pairing")),
}
SOCKET_FLAG = "gateway/LOCAL_SOCKET_V1"
TLS_FLAG = "gateway/DIRECT_TLS_V2"
DIRECT_PORT = 18443


def read_url(url, limit):
    request = Request(url, headers={"User-Agent": "MusicPanel-Installer", "Accept": "application/json"
                                   if url.startswith(API) else "application/octet-stream"})
    with urlopen(request, timeout=20) as response:
        if urlsplit(response.geturl()).scheme != "https":
            raise ValueError("GitHub 下载未使用 HTTPS。")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("GitHub 响应超出预期大小。")
    return data


def required_assets(mode):
    required = {MODULE[item] for item in modes_for(mode)} | {"SHA256SUMS"}
    if "ts6" in modes_for(mode):
        required.add(GATEWAY)
    return required


def modes_for(mode):
    return tuple(MODULE) if mode == "all" else (mode,)


def download_release(mode, tag=None):
    required = required_assets(mode)
    selected = None
    if tag:
        if not re.fullmatch(r"v[0-9][0-9A-Za-z._-]{0,63}", tag):
            raise ValueError("Release 标签应以 v 开头并包含版本号。")
        releases = [json.loads(read_url(f"{API}/tags/{quote(tag)}", 2_000_000))]
    else:
        releases = json.loads(read_url(f"{API}?per_page=100", 16_000_000))
        releases.sort(key=lambda release: release.get("published_at") or "", reverse=True)
    for release in releases:
        assets = {asset["name"]: asset["browser_download_url"] for asset in release["assets"]}
        if not release["draft"] and (tag or not release["prerelease"]) and required <= assets.keys():
            selected = release["tag_name"], assets
            break
    if selected is None:
        raise ValueError(f"没有找到包含 {', '.join(sorted(required))} 的 Release；没有修改本机。")
    version, assets = selected
    if not re.fullmatch(r"v[0-9][0-9A-Za-z._-]{0,63}", version):
        raise ValueError("不支持这个 Release 标签。")

    def get(name, limit):
        expected = f"https://github.com/{REPO}/releases/download/{quote(version)}/{name}"
        if assets[name] != expected:
            raise ValueError("Release 资产地址与预期不符。")
        return read_url(expected, limit)

    return version, verified_assets(mode, get)


def local_release(mode, directory):
    def get(name, limit):
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"本地产物目录中缺少普通文件：{name}。")
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError(f"本地文件超出预期大小：{name}。")
        return data

    return "本地构建", verified_assets(mode, get)


def verified_assets(mode, get):
    sums = {}
    for line in get("SHA256SUMS", 128_000).decode("utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})[ \t]+\*?([^/\\]+)", line.strip())
        if match:
            digest, name = match.groups()
            if name in sums:
                raise ValueError("Release 校验表含有重复文件名。")
            sums[name] = digest.lower()
    files = {}
    for name in sorted(required_assets(mode) - {"SHA256SUMS"}):
        data = get(name, 4_000_000)
        if hashlib.sha256(data).hexdigest() != sums.get(name):
            raise ValueError(f"{name} 的 SHA-256 与校验表不符。")
        files[name] = data
    for item in modes_for(mode):
        if not files[MODULE[item]].startswith(b"MZ"):
            raise ValueError(f"{MODULE[item]} 不是有效的 PE 文件。")
    return files


def unpack_gateway(data):
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        required = names - {SOCKET_FLAG, TLS_FLAG}
        if (required != GATEWAY_FILES or len(entries) != len(names)
                or any(entry.file_size > 512_000 for entry in entries)):
            raise ValueError("网关包包含意外文件或文件过大。")
        return {entry.filename: archive.read(entry) for entry in entries}


def ask(label, default=None, valid=lambda value: bool(value)):
    while True:
        reply = input(f"{label}{f' [{default}]' if default is not None else ''}: ").strip()
        value = reply or default
        if value is not None and valid(value):
            return value
        print("输入无效，请重试。")


def yes(label, default=False):
    return ask(label + " (y/n)", "y" if default else "n", lambda x: x.lower() in ("y", "n")).lower() == "y"


def secret(label, existing=None):
    while True:
        value = getpass(label + (" [留空保留]" if existing else "") + ": ") or existing
        if value and all(ord(c) >= 32 and ord(c) != 127 for c in value):
            return value
        print("请输入有效的凭据。")


def number(label, default, minimum, maximum):
    return int(ask(label, str(default) if default is not None else None, lambda x: re.fullmatch(r"[0-9]{1,8}", x)
                   and minimum <= int(x) <= maximum))


def lookup(data, section, key, default=None):
    for name in section.split("."):
        data = data.get(name, {})
    return data.get(key, default)


def toml_value(text, section, key, value):
    """Patch a normal TS3AudioBot field without reformatting unrelated TOML."""
    original = tomllib.loads(text)
    expected = deepcopy(original)
    table = expected
    for name in section.split("."):
        table = table.setdefault(name, {})
    if table.get(key) == value:
        return text
    table[key] = value
    rendered = f"{key} = {json.dumps(value, ensure_ascii=False)}"
    heading = re.search(rf"(?m)^[ \t]*\[{re.escape(section)}\][ \t]*(?:#.*)?$", text)
    if heading:
        end = re.search(r"(?m)^[ \t]*\[", text[heading.end():])
        end = heading.end() + end.start() if end else len(text)
        body = text[heading.end():end]
        key_line = re.search(rf"(?m)^([ \t]*){re.escape(key)}[ \t]*=([^\n]*)$", body)
        if key_line:
            # Reject multiline/custom assignments instead of overwriting their surrounding text.
            old = tomllib.loads(key_line.group(0)).get(key)
            if old != lookup(original, section, key):
                raise ValueError(f"请手动设置 [{section}] 的 {key}，安装器不会覆盖这个格式。")
            rhs = key_line.group(2)
            quote_char = None
            escaped = False
            comment = ""
            for index, char in enumerate(rhs):
                if escaped:
                    escaped = False
                elif quote_char == '"' and char == "\\":
                    escaped = True
                elif quote_char and char == quote_char:
                    quote_char = None
                elif not quote_char and char in ("'", '"'):
                    quote_char = char
                elif not quote_char and char == "#":
                    comment = " " + rhs[index:]
                    break
            body = body[:key_line.start()] + key_line.group(1) + rendered + comment + body[key_line.end():]
            edited = text[:heading.end()] + body + text[end:]
        else:
            edited = text[:heading.end()] + "\n" + rendered + text[heading.end():]
    else:
        edited = text.rstrip() + f"\n\n[{section}]\n{rendered}\n"
    if tomllib.loads(edited) != expected:
        raise ValueError(f"配置结构不支持自动写入 [{section}] 的 {key}；请按文档手动配置。")
    return edited


def add_onconnect(bot, global_config, dll):
    old = lookup(tomllib.loads(bot), "events", "onconnect",
                 lookup(global_config, "bot.events", "onconnect", ""))
    pattern = r"(?:^|[\s(])!plugin\s+load\s+[\"']?" + re.escape(dll) + r"(?=[\"'\s)]|$)"
    if re.search(pattern, old, re.IGNORECASE):
        return bot
    load = "!plugin load " + dll
    value = (old + f" ({load})" if old.startswith("!xecute ") else
             f"!xecute ({old}) ({load})" if old else load)
    return toml_value(bot, "events", "onconnect", value)


def add_rights(text, mode, selector, rights):
    start, stop = f"# BEGIN MusicPanel {mode}", f"# END MusicPanel {mode}"
    tomllib.loads(text)
    pattern = re.compile(rf"(?ms)^{re.escape(start)}\n.*?^{re.escape(stop)}(?:\n|$)")
    starts = len(re.findall(rf"(?m)^{re.escape(start)}$", text))
    stops = len(re.findall(rf"(?m)^{re.escape(stop)}$", text))
    if starts != stops or starts > 1 or (starts and not pattern.search(text)):
        raise ValueError("MusicPanel 权限块标记不完整；请先检查 rights.toml。")
    body = "\n".join(("  " + json.dumps(item) + ",") for item in rights)
    # TS3AudioBot ORs matchers at the same level; keep a group and the non-API check separate.
    match = f"{selector}\n\n[[rule.rule]]\n" if selector else ""
    block = f'{start}\n[[rule]]\n{match}isapi = false\n"+" = [\n{body}\n]\n{stop}\n'
    result = pattern.sub(lambda _: block, text, count=1) if starts else text.rstrip() + "\n\n" + block
    tomllib.loads(result)
    return result


def choose_panel_rights(text, mode, view, control):
    ts6 = mode == "ts6-users"
    label = "TS6" if ts6 else "TS3"
    allowed = ("channel", "keep", "group") if ts6 else ("keep", "group")
    default = "channel" if ts6 and "cmd.ts6panel.join" not in text else "keep"
    choices = ("channel=同频道、keep=保留、group=指定频道组" if ts6
               else "keep=沿用现有机器人命令权限、group=指定频道组")
    scope = ask(f"{label} 面板授权：{choices}", default, lambda value: value in allowed)
    if scope == "keep":
        return text, f"{label} 面板：沿用现有权限，不新增命令授权。"
    group = (number("使用面板的现有 TeamSpeak 频道组 ID（不是频道 ID）", None, 1, 99999999)
             if scope == "group" else None)
    controls = yes(f"允许{label}面板控制播放（否则只读）", True)
    selector = f"channelgroupid = [{group}]" if group is not None else None
    audience = f"频道组 {group}" if group is not None else "机器人同频道用户"
    return add_rights(text, mode, selector, control if controls else view), (
        f"{label} 面板：{audience}，{'允许播控' if controls else '只读'}。")


def managed_path(data, value, label):
    path = data / value
    if not path.resolve().is_relative_to(data):
        raise ValueError(f"{label} 不在数据目录中。请用手动安装步骤处理自定义路径。")
    return path


def bot_config(data):
    candidates = sorted(path for path in data.glob("bots/*/bot.toml") if path.is_file())
    if not candidates:
        raise ValueError("找不到 bots/*/bot.toml。请先配置并运行 TS3AudioBot。")
    if len(candidates) == 1:
        return candidates[0]
    for index, path in enumerate(candidates, 1):
        print(f"{index}. {path.parent.name}")
    return candidates[number("选择要安装的机器人", 1, 1, len(candidates)) - 1]


def https_origin(text):
    try:
        origin = urlsplit(text)
        if (origin.scheme == "https" and origin.username is None and origin.password is None
                and re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}",
                                 origin.hostname or "")
                and origin.path in ("", "/") and not origin.query and not origin.fragment
                and origin.port != 0 and origin.netloc.lower() ==
                origin.hostname + (f":{origin.port}" if origin.port is not None else "")):
            return f"https://{origin.netloc.lower()}"
    except ValueError:
        pass
    return None


def socket_origin(value):
    base = https_origin(value.removesuffix("/").removesuffix("/musicpanel"))
    return base + "/musicpanel" if base else None


def direct_origin(value, port):
    try:
        if not value or any(ord(char) <= 32 or char == "\\" for char in value):
            return None
        address = urlsplit(value if "://" in value else "https://" + value)
        host = address.hostname
        if (address.scheme != "https" or not host or address.username is not None or address.password is not None
                or address.path not in ("", "/") or address.query or address.fragment or address.port == 0):
            return None
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_unspecified or ip.is_multicast or getattr(ip, "scope_id", None):
                return None
            host = f"[{ip}]" if ip.version == 6 else str(ip)
        except ValueError:
            if not https_origin("https://" + host):
                return None
        return f"https://{host}:{address.port or port}"
    except ValueError:
        return None


def tls_material(destination, scratch):
    cert, key = destination / "direct-cert.pem", destination / "direct-key.pem"
    for path in (cert, key):
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_uid != os.geteuid())):
            raise ValueError("现有 MusicPanel TLS 文件必须是当前用户的普通文件。")
    if cert.exists() != key.exists():
        raise ValueError("已有证书或私钥缺失。请恢复配套文件，或备份并移走两者后重新安装。")
    if cert.exists():
        try:
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key)
        except ssl.SSLError:
            raise ValueError("已有 MusicPanel 证书与私钥无效或不匹配。") from None
        cert_data, key_data = cert.read_bytes(), key.read_bytes()
    else:
        executable = shutil.which("openssl")
        if not executable:
            raise ValueError("首次启动 HTTPS 需要 openssl 生成本机证书，请先安装。")
        new_cert, new_key = scratch / "direct-cert.pem", scratch / "direct-key.pem"
        result = subprocess.run([executable, "req", "-new", "-x509", "-newkey", "ec",
                                 "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-sha256",
                                 "-days", "3650", "-subj", "/CN=MusicPanel Gateway",
                                 "-addext", "basicConstraints=critical,CA:FALSE",
                                 "-keyout", str(new_key), "-out", str(new_cert)],
                                capture_output=True, timeout=10, check=False)
        if result.returncode:
            raise ValueError("无法生成 MusicPanel 本机 TLS 证书；请检查 OpenSSL。")
        cert_data, key_data = new_cert.read_bytes(), new_key.read_bytes()
    pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert_data.decode("ascii"))).hexdigest()
    return {"cert": str(cert), "key": str(key), "pin": pin}, [file_plan(cert, cert_data, True),
                                                             file_plan(key, key_data, True)]


def check_direct_port(port):
    try:
        with socket.socket(socket.AF_INET6 if socket.has_dualstack_ipv6() else socket.AF_INET,
                           socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if probe.family == socket.AF_INET6:
                probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            probe.bind(("::" if probe.family == socket.AF_INET6 else "0.0.0.0", port))
    except OSError as error:
        raise ValueError(f"无法监听 TCP {port}，请换一个端口（--gateway-port）：{error.strerror}") from None


def prepare_socket(bot, origin, bundle, direct, port):
    if bundle.get(SOCKET_FLAG) != b"1\n":
        raise ValueError("该发行包不支持本机套接字，请选择新版网关包。")
    if direct and bundle.get(TLS_FLAG) != b"2\n":
        raise ValueError("该发行包不支持直接 HTTPS，请使用同一 Release 的网关和客户端。")
    home = Path.home()
    destination = Path(ask("网关安装目录", str(home / ".local/share/musicpanel-gateway"))).expanduser().absolute()
    if destination.is_symlink() or (destination.exists() and
            (not destination.is_dir() or destination.stat().st_mode & 0o077)):
        raise ValueError("网关安装目录必须是权限为 0700 的普通目录。")
    saved = destination / "gateway.json"
    if saved.is_symlink():
        raise ValueError("不支持符号链接网关配置。")
    previous = json.loads(saved.read_text()) if saved.exists() else {}
    old_socket = previous.get("bridge", {}).get("socket")
    directory = bot.parent / ".musicpanel-socket"
    path = directory / "panel.sock"
    if old_socket and old_socket != str(path):
        raise ValueError("此网关目录已绑定其他机器人；请改用独立网关目录。")
    if directory.is_symlink() or (directory.exists() and (not directory.is_dir()
            or directory.stat().st_uid != os.geteuid() or directory.stat().st_mode & 0o077)):
        raise ValueError("本机套接字目录必须由运行向导的账号所有，权限为 0700。")
    key = bot.parent / "musicpanel-ts6-pair.key"
    if key.is_symlink():
        raise ValueError("不支持符号链接自动配对密钥。")
    if key.exists():
        fields = key.read_text(encoding="ascii").split()
        if len(fields) != 2 or not re.fullmatch(UID, fields[0]) or not re.fullmatch(r"[0-9a-f]{64}", fields[1]):
            raise ValueError("现有自动配对密钥无效；请先备份并检查。")
        server_uid, secret = fields
    else:
        server_uid = b64encode(secrets.token_bytes(20)).decode("ascii")
        secret = secrets.token_hex(32)
    address = lookup(tomllib.loads(bot.read_text()), "connect", "address", "")
    if address.startswith("[") or address.count(":") == 1:
        address = urlsplit("//" + address).hostname or ""
    if ":" in address:
        address = f"[{address}]"
    default = previous.get("origin") or socket_origin("https://" + address)
    normalize = socket_origin
    if direct:
        def normalize(value):
            return direct_origin(value, port)
        # An older reverse-proxy URL is not necessarily the TeamSpeak host.
        default = previous.get("origin") if "tls" in previous else normalize(address)
        if default and urlsplit(default).hostname in ("127.0.0.1", "::1", "localhost"):
            default = None
        if previous.get("listen_port") != port or "tls" not in previous:
            check_direct_port(port)
    if not origin:
        label = ("玩家可访问的网关地址（可复用进服域名/IP；默认 TCP " + str(port) + "）"
                 if direct else "现有 HTTPS 入口（推荐复用进服域名；可带端口）")
        origin = ask(label, default, normalize)
    origin = normalize(origin)
    if origin is None:
        raise ValueError("请输入可达的域名或 IP，必要时附外部端口。")
    config = {"origin": origin, "bridge": {"socket": str(path), "server_uid": server_uid}, "pair_secret": secret}
    old_bridge = previous.get("bridge", {})
    if old_bridge.get("server_uid") == server_uid and re.fullmatch(UID, old_bridge.get("bot_uid", "")):
        config["bridge"]["bot_uid"] = old_bridge["bot_uid"]
    if previous.get("lyrics_api"):
        config["lyrics_api"] = previous["lyrics_api"]
    return destination, directory, key, config


def proxy_snippets(port):
    nginx = ("location ^~ /musicpanel/v1/ {\n"
             f"    proxy_pass http://127.0.0.1:{port}/v1/;\n"
             "    proxy_read_timeout 75s;\n}\n")
    caddy = ("handle /musicpanel/v1/* {\n"
             "    uri strip_prefix /musicpanel\n"
             f"    reverse_proxy 127.0.0.1:{port}\n}}\n")
    return nginx, caddy


def gateway_unit(command):
    def escaped(value):
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("网关安装路径含有不支持的控制字符。")
        return json.dumps(value.replace("%", "%%").replace("$", "$$"), ensure_ascii=False)

    return ("[Unit]\nDescription=MusicPanel TS6 Gateway\n\n[Service]\nType=simple\nUMask=0077\n"
            "NoNewPrivileges=true\nRestart=on-failure\nRestartSec=3\nExecStart=" +
            " ".join(escaped(part) for part in command) + "\n\n[Install]\nWantedBy=default.target\n")


def plan_gateway_service(command, port):
    if not shutil.which("systemctl") or subprocess.run(
            ["systemctl", "--user", "show-environment"], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, check=False).returncode:
        return None
    if not yes("同时启用并启动当前用户的 systemd 网关服务", True):
        return None
    config = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    unit = "musicpanel-gateway.service" if port in (18063, DIRECT_PORT) else f"musicpanel-gateway-{port}.service"
    return file_plan(config / "systemd/user" / unit, gateway_unit(command))


def check_loopback_ports(*ports):
    if not shutil.which("ss"):
        raise ValueError("请安装 iproute2，向导会用 ss 检查反代的回环端口。")
    output = subprocess.run(["ss", "-H", "-ltn"], text=True, capture_output=True, check=True).stdout
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        address, _, port = fields[-2].rpartition(":")
        if port.isdecimal() and int(port) in ports and address not in ("127.0.0.1", "[::1]", "::1"):
            raise ValueError(f"端口 {port} 已有非回环监听，请为网关选择空闲端口（--gateway-port）。")


def docker_container(data):
    name = ask("现有机器人容器名", "ts3audiobot", lambda x: re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", x))
    result = subprocess.run(["docker", "inspect", "--type", "container", "--format", "{{json .Mounts}}", name],
                            text=True, capture_output=True, check=False)
    if result.returncode or not any(mount.get("Type") == "bind" and
        Path(mount["Source"]).resolve() == data for mount in json.loads(result.stdout)):
        raise ValueError("该容器没有直接挂载所选机器人数据目录；请选择正确容器。")
    return name


def restart_plan(data, automatic=False):
    choice = ask("生效方式：docker、user-systemd、systemd 或 manual（稍后手动加载）",
                 "docker" if automatic else "manual",
                 lambda x: x in ("docker", "user-systemd", "systemd", "manual"))
    if choice == "manual":
        return [], None
    if choice == "docker":
        name = docker_container(data)
        ids = subprocess.run(["docker", "ps", "-q"], text=True, capture_output=True, check=True).stdout.split()
        inventory = subprocess.run(
            ["docker", "inspect", "--type", "container", "--format",
             "{{json .Id}} {{json .Name}} {{json .HostConfig.NetworkMode}}", *ids],
            text=True, capture_output=True, check=True).stdout
        decoder = json.JSONDecoder()
        containers = []
        for line in inventory.splitlines():
            row = []
            for _ in range(3):
                value, end = decoder.raw_decode(line)
                row.append(value)
                line = line[end:].lstrip()
            containers.append(row)
        return docker_restart_commands(name, containers), name
    name = ask("现有机器人 systemd 服务名", "ts3audiobot.service",
               lambda x: re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,127}\.service", x))
    ctl = ["systemctl", "--user"] if choice == "user-systemd" else ["systemctl"]
    result = subprocess.run(ctl + ["show", "-p", "LoadState", "--value", name],
                            capture_output=True, text=True, check=False)
    if result.returncode or result.stdout.strip() != "loaded":
        raise ValueError("找不到所选 systemd 服务。")
    if choice == "systemd":
        ctl = ["sudo", "--"] + ctl
    return [ctl + ["restart", name]], None


def docker_restart_commands(name, containers):
    target = next((row for row in containers if row[1].lstrip("/") == name or row[0].startswith(name)), None)
    if target is None:
        raise ValueError("选定的机器人容器当前未运行。")
    result = []
    visited = set()

    def add(container):
        id_, label, _ = container
        if id_ in visited:
            return
        visited.add(id_)
        result.append(["docker", "restart", label.lstrip("/")])
        for row in containers:
            network = row[2].removeprefix("container:")
            if network != row[2] and network and (id_.startswith(network) or label.lstrip("/") == network):
                add(row)

    add(target)
    return result


def apply_restart(plan):
    for command in plan:
        subprocess.run(command, check=True, timeout=90)


def socket_announcement(config):
    bridge = config["bridge"]
    marker = f"{bridge['server_uid']} {bridge['bot_uid']} {config['origin']}"
    return f"MusicPanel-TS6-v2 {marker} {config['tls']['pin']}" if config.get("tls") else f"MusicPanel-TS6-v1 {marker}"


def register_hidden(roster, admin, config):
    marker = socket_announcement(config)
    with roster.session(admin) as call:
        def info():
            rows = call("serverinfo")
            if len(rows) != 1 or "virtualserver_hostmessage_mode" not in rows[0]:
                raise ValueError("无法读取目标服当前的主机消息。")
            return rows[0]

        old = info()
        bot_uid = config["bridge"]["bot_uid"]
        if sum(row.get("client_type") == "0" and row.get("client_unique_identifier") == bot_uid
               for row in call("clientlist -uid")) != 1:
            raise ValueError("目标虚拟服务器中没有找到预期的机器人。")
        old_message = old.get("virtualserver_hostmessage", "").strip()
        old_lines = [line.split() for line in old_message.splitlines()]
        same = (len(old_lines) == 1 and len(old_lines[0]) in (4, 5) and
                old_lines[0][0] in ("MusicPanel-TS6-v1", "MusicPanel-TS6-v2") and
                old_lines[0][1:3] == marker.split()[1:3])
        if old["virtualserver_hostmessage_mode"] != "0" or (old_message and not same):
            raise ValueError("主机消息已在使用，没有覆盖或更改其显示模式。")
        if old_message != marker:
            call("serveredit virtualserver_hostmessage_mode=0 virtualserver_hostmessage=" + roster.escape(marker))
        new = info()
        if new["virtualserver_hostmessage_mode"] != "0" or new.get("virtualserver_hostmessage") != marker:
            raise ValueError("写入后未读回隐藏登记。")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def status_ready(origin):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    request = Request(origin + "/v1/status", data=b"{}", headers={"Content-Type": "application/json"})
    try:
        with opener.open(request, timeout=4):
            return False
    except HTTPError as error:
        with error:
            if error.code == 401:
                try:
                    return json.loads(error.read(2048)) == {"error": "unauthorized"}
                except ValueError:
                    pass
        return False
    except (OSError, ValueError):
        return False


def file_plan(path, content, private=False):
    return path, content if isinstance(content, bytes) else content.encode("utf-8"), private


def atomic_write(path, content, mode):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fchmod(handle.fileno(), mode)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def planned_changes(plans):
    changes = []
    seen = set()
    for path, content, private in plans:
        resolved = path.resolve()
        if resolved in seen:
            raise ValueError(f"安装目标互相重叠：{path}")
        seen.add(resolved)
        exists = path.exists()
        if path.is_symlink() or (exists and (not path.is_file() or not os.access(path, os.W_OK)
                                             or path.stat().st_uid != os.geteuid())):
            raise ValueError(f"不能替换该文件；请用拥有机器人数据文件的维护账号运行：{path}")
        old = path.read_bytes() if exists else None
        mode = path.stat().st_mode & 0o777 if exists else 0o644
        if old != content or (private and mode != 0o600):
            changes.append((path, content, old, mode, 0o600 if private else mode))
    return changes


def install(data, plans):
    changes = planned_changes(plans)
    if not changes:
        print("内容已是最新，没有写入。")
        return
    backup = Path(mkdtemp(prefix=".musicpanel-backup-", dir=data))
    manifest = {}
    for index, (path, _, old, mode, _) in enumerate(changes):
        if old is not None:
            (backup / str(index)).write_bytes(old)
        manifest[str(path)] = {"copy": str(index) if old is not None else None, "mode": oct(mode)}
    (backup / "files.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    completed = []
    try:
        for path, content, old, mode, new_mode in changes:
            atomic_write(path, content, new_mode)
            completed.append((path, old, mode))
    except (OSError, KeyboardInterrupt):
        for path, old, mode in reversed(completed):
            if old is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, old, mode)
        raise
    finally:
        print(f"备份与恢复文件清单：{backup}")


def start_gateway(unit):
    if unit is None:
        return False
    ctl = ["systemctl", "--user"]
    name = unit[0].name
    return all(subprocess.run(ctl + list(command), check=False, timeout=25).returncode == 0
               for command in (("daemon-reload",), ("enable", name), ("restart", name), ("is-active", name)))


def source_commands(selected, controls):
    read = {"yun": "list", "bili": "queue"}
    return [f"cmd.{source}.{item}" for source in selected
            for item in (SOURCE_RIGHTS[source] if controls else (read[source],))]


def config_plan(path, config):
    return file_plan(path, json.dumps(config, ensure_ascii=False, indent=2) + "\n", True)


def pinned_status_ready(origin, pin, env):
    script = """
from http.client import HTTPException
import json
import sys
from urllib.parse import urlsplit
from musicpanel_protocol.pairing import gateway_connection, gateway_route
url = urlsplit(sys.argv[1])
try:
    conn = gateway_connection(url, sys.argv[2], timeout=3)
    try:
        conn.request("POST", gateway_route(url, "status"), b"{}",
                     {"Content-Type": "application/json", "Connection": "close"})
        response = conn.getresponse()
        ready = response.status == 401 and json.loads(response.read(2048)) == {"error": "unauthorized"}
    finally:
        conn.close()
except (OSError, HTTPException, ValueError):
    ready = False
sys.exit(0 if ready else 1)
"""
    try:
        result = subprocess.run([sys.executable, "-B", "-c", script, origin, pin], env=env,
                                capture_output=True, timeout=8, check=False)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def finish_socket(config, config_file, unit, destination, serve, port, restarted, register=False):
    tls = config.get("tls")
    if not tls:
        check_loopback_ports(port)
    script = ("import json,sys; from musicpanel_gateway.bot import SocketBot; "
              "c=json.load(sys.stdin); print(SocketBot(c['bridge'],c['pair_secret']).identity() or '')")
    env = dict(os.environ, PYTHONPATH=f"{destination / 'gateway'}:{destination / 'protocol'}")
    deadline = time.monotonic() + (70 if restarted else 3)
    bot_uid = ""
    while time.monotonic() < deadline:
        check = subprocess.run([sys.executable, "-B", "-c", script], input=json.dumps(config), text=True,
                               capture_output=True, env=env, timeout=4, check=False)
        if not check.returncode and re.fullmatch(UID, check.stdout.strip()):
            bot_uid = check.stdout.strip()
            break
        time.sleep(.5)
    if tls:
        print(f"网关直接监听 TCP {port}。如有云安全组或路由器，请只放行这一条入站；不需要反代。")
    else:
        print(f"现有反代站点内加入 {destination / 'nginx-musicpanel.conf'}（Caddy 用 {destination / 'caddy-musicpanel.conf'}）。")
    if not bot_uid:
        print("待完成：本机未读到机器人身份。检查模块是否已加载、机器人是否在线，再重跑向导。")
        return False
    if config["bridge"].get("bot_uid", bot_uid) != bot_uid:
        print("待完成：机器人身份与该网关原有登记不一致。迁移身份时请使用新的网关目录后重新登记。")
        return False
    config["bridge"]["bot_uid"] = bot_uid
    atomic_write(*config_plan(config_file, config)[:2], 0o600)
    start_gateway(unit)
    print("在 TeamSpeak 虚拟服务器的「主机消息」填入以下内容，显示模式设为「不显示」。原欢迎提示照常显示：")
    print(socket_announcement(config))
    for _ in range(8):
        ready = (pinned_status_ready(f"https://127.0.0.1:{port}", tls["pin"], env)
                 if tls else status_ready(f"http://127.0.0.1:{port}"))
        if ready:
            break
        time.sleep(.25)
    else:
        print("待完成：本机网关尚未可用。启动命令：" + shlex.join(serve))
        return False
    registered = not register
    if register:
        spec = spec_from_file_location("musicpanel_install_roster", destination / "gateway/musicpanel_gateway/roster.py")
        roster = module_from_spec(spec)
        spec.loader.exec_module(roster)
        admin = {"port": number("现有本机原始 ServerQuery 端口", 10011, 1, 65535),
                 "sid": number("目标 TeamSpeak 虚拟服务器 ID", 1, 1, 9999999),
                 "user": ask("已有管理员 Query 用户名"), "password": secret("管理员 Query 密码（不保存）")}
        try:
            register_hidden(roster, admin, config)
        except (OSError, ValueError) as error:
            reason = str(error) if isinstance(error, ValueError) else "无法连接本机 ServerQuery"
            print(f"未自动登记：{reason} 请核对后手动登记。")
        else:
            registered = True
            print("已写入不显示的主机消息；原欢迎消息未更改。")
    external = (pinned_status_ready(config["origin"], tls["pin"], env) if tls else status_ready(config["origin"]))
    if not external:
        if tls:
            print(f"本机 TLS 和证书指纹已验过；尚未从本机访问 {config['origin']}。请从玩家网络验收端口。")
            print("家庭网络不支持 NAT 回流时，本机访问失败不代表公网也失败。")
        else:
            print(f"待完成：HTTPS 路由尚未验证。加好反代后，从客户端网络检查 {config['origin']}/v1/status。")
        return False
    print("本机机器人和 HTTPS 已就绪。登记并重连后，在 TS6 首次点「允许」，进入机器人频道验收。")
    return registered


def main():
    os.umask(0o077)
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("mode", nargs="?", choices=MODES)
    source = args.add_mutually_exclusive_group()
    source.add_argument("--release", help="指定已发布标签；默认选该模式最新的完整稳定 Release")
    source.add_argument("--assets-dir", type=Path, help="从同一目录读取已构建的服务端文件和 SHA256SUMS，不访问 GitHub")
    args.add_argument("--origin", help="玩家访问的域名或 IP，例如 ts.example.org（直连默认 TCP 18443）")
    args.add_argument("--reverse-proxy", action="store_true", help="可选：复用已有反代，不额外监听公网端口")
    args.add_argument("--gateway-port", type=int, help="本机网关端口：直连默认 18443，反代默认 18063")
    args.add_argument("--register-host-message", action="store_true", help="仅用一次现有本机管理 Query 自动登记；不保存凭据")
    options = args.parse_args()
    if sys.platform != "linux" or os.geteuid() == 0:
        raise ValueError("请在 Linux 上以有权写入机器人数据目录的普通账号运行，不要用 sudo。")
    if not sys.stdin.isatty():
        raise ValueError("安装器需要终端，以便交互确认和隐藏输入凭据。")
    direct = not options.reverse_proxy
    port = options.gateway_port if options.gateway_port is not None else DIRECT_PORT if direct else 18063
    if not 1024 <= port <= 65535:
        raise ValueError("以普通账号运行时，网关端口须在 1024–65535。")

    mode = options.mode or ask("安装哪些组件：ts3、ts6 或 all", "all", lambda x: x in MODES)
    has_ts6 = "ts6" in modes_for(mode)
    if not has_ts6 and (options.register_host_message or options.origin or options.reverse_proxy or options.gateway_port):
        raise ValueError("网关选项用于 ts6 或 all 模式。")
    normalize = (lambda value: direct_origin(value, port)) if direct else socket_origin
    if options.origin and not normalize(options.origin):
        raise ValueError("--origin 须是有效的网关地址。")
    version, files = (local_release(mode, options.assets_dir.expanduser()) if options.assets_dir is not None
                      else download_release(mode, options.release))
    with TemporaryDirectory(prefix="musicpanel-install-") as scratch:
        return run_install(mode, version, files, Path(scratch), port, origin=options.origin,
                           direct=direct, register=options.register_host_message)


def run_install(mode, version, files, scratch, port=DIRECT_PORT, *, origin=None, direct=True, register=False):
    modes = modes_for(mode)
    print(f"已校验 {version} · " + " + ".join(MODULE[item] for item in modes))
    data = Path(ask("TS3AudioBot 数据目录", str(Path.cwd() / "data"))).expanduser().resolve(strict=True)
    config_path = data / "ts3audiobot.toml"
    global_config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    bot = bot_config(data)
    plugins = managed_path(data, lookup(global_config, "plugins", "path", "plugins"), "插件路径")
    rights = managed_path(data, lookup(global_config, "rights", "path", "rights.toml"), "权限文件")
    if not rights.is_file():
        raise ValueError("权限文件不存在，请先运行原版机器人生成 rights.toml。")
    selected = ()
    if "ts3" in modes:
        sources = ask("现有音源：yun、bili 或 both", "both", lambda x: x in ("yun", "bili", "both"))
        selected = SOURCE_RIGHTS if sources == "both" else (sources,)
    deployment = ask("机器人运行方式：native 或 docker", "native", lambda x: x in ("native", "docker"))
    has_ts6 = "ts6" in modes
    merged_rights = rights.read_text(encoding="utf-8")
    plans = []
    if has_ts6:
        bundle = unpack_gateway(files[GATEWAY])
        destination, socket_dir, pair_key, config = prepare_socket(bot, origin, bundle, direct, port)
        server_uid, key = config["bridge"]["server_uid"], config["pair_secret"]
        if direct:
            config["tls"], tls_files = tls_material(destination, scratch)
            config["listen_port"] = port
            plans.extend(tls_files)
        else:
            check_loopback_ports(port)
    access_plan = []
    if "ts3" in modes:
        view = ["cmd.song"] + source_commands(selected, False)
        control = ["cmd.song", "cmd.seek", "cmd.pause", "cmd.volume"] + source_commands(selected, True)
        merged_rights, access = choose_panel_rights(merged_rights, "ts3", view, control)
        access_plan.append(access)
    if has_ts6:
        gateway = ["/usr/bin/env", f"MUSICPANEL_PYTHON={sys.executable}", "/bin/sh",
                   str(destination / "gateway/gateway.sh"), "--db", str(destination / "grants.sqlite3")]
        serve = [*gateway, "serve", "--config", str(destination / "gateway.json"), "--port", str(port)]
        unit = plan_gateway_service(serve, port)
        if unit:
            plans.append(unit)
        merged_rights, access = choose_panel_rights(merged_rights, "ts6-users",
                                                   ["cmd.ts6panel.join"], ["cmd.ts6panel.join", "cmd.ts6panel.control"])
        access_plan.append(access)
        config_file = destination / "gateway.json"
        plans.extend(file_plan(destination / name, bundle[name]) for name in sorted(GATEWAY_FILES))
        plans.append(file_plan(pair_key, f"{server_uid} {key}\n", True))
        if not direct:
            nginx, caddy_config = proxy_snippets(port)
            plans.extend((file_plan(destination / "nginx-musicpanel.conf", nginx),
                          file_plan(destination / "caddy-musicpanel.conf", caddy_config)))
        plans.append(config_plan(config_file, config))
    onconnect = bot.read_text(encoding="utf-8")
    for item in modes:
        dll = MODULE[item]
        plans.append(file_plan(plugins / dll, files[dll]))
        onconnect = add_onconnect(onconnect, global_config, dll)
    plans.extend((file_plan(bot, onconnect), file_plan(rights, merged_rights)))
    restart, _ = restart_plan(data, has_ts6 and direct and deployment == "docker")
    changes = planned_changes(plans)
    for path, *_ in changes:
        print(f"  {path}")
    for access in access_plan:
        print("  " + access)
    if has_ts6 and direct:
        print(f"  MusicPanel 独立监听 TCP {port}（TLS）。")
    if register:
        print("  如目标服主机消息未占用，将通过已有本机管理 Query 写入不显示的登记。")
    for command in restart:
        print("  生效：" + shlex.join(command))
    if not yes("确认以上计划并备份、安装"):
        print("已取消。")
        return 0
    if has_ts6:
        socket_dir.mkdir(mode=0o700, exist_ok=True)
    install(data, plans)
    if restart:
        apply_restart(restart)
    needs_load = any(path.parent == plugins or path in (bot, rights) for path, *_ in changes)
    if not restart and needs_load:
        print("请重启机器人，或重载权限并加载模块：")
        print("  !rights reload")
        for item in modes:
            print("  !plugin load " + MODULE[item])
    if not has_ts6:
        if restart or not needs_load:
            print("请用同频道的 TS3 客户端核对面板和权限。")
            return 0
        return 3
    ready = finish_socket(config, config_file, unit, destination, serve, port, bool(restart), register)
    return 0 if ready and (restart or not needs_load) else 3


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("\n已取消。")
    except HTTPError as error:
        sys.exit(f"GitHub 请求失败：HTTP {error.code}。")
    except (OSError, ValueError, BadZipFile, EOFError, subprocess.SubprocessError) as error:
        sys.exit(f"安装未完成：{error}")
