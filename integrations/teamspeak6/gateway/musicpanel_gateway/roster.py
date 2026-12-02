"""Local ServerQuery session used by the optional installer registration."""

from contextlib import contextmanager
import re
import secrets
import socket


UID = re.compile(r"[A-Za-z0-9+/]{27}=")
UNESCAPE = dict(zip("sp/\\nrt", " |/\\\n\r\t"))
ESCAPE = {v: "\\" + k for k, v in UNESCAPE.items()}


def escape(value):
    return "".join(ESCAPE.get(char, char) for char in value)


def rows(text):
    return [{k: re.sub(r"\\(.)", lambda match: UNESCAPE.get(match[1], match[1]), v)
             for k, v in (word.split("=", 1) for word in row.split() if "=" in word)}
            for row in text.split("|")]


class QueryError(ValueError):
    pass


@contextmanager
def session(config):
    # ServerQuery credentials stay on the gateway host.
    address = ("127.0.0.1", int(config.get("port", 10011)))
    with socket.create_connection(address, timeout=2) as sock, sock.makefile("rwb") as stream:
        if not stream.readline(4096).startswith(b"TS3"):
            raise QueryError("Wrong ServerQuery greeting")

        def call(command):
            stream.write((command + "\n").encode())
            stream.flush()
            payload = []
            remaining = 512 * 1024
            while remaining > 0:
                line = stream.readline(min(65536, remaining))
                remaining -= len(line)
                if not line:
                    break
                text = line.decode().strip()
                if text.startswith("error "):
                    if not text.startswith("error id=0 "):
                        code = re.match(r"error id=(\d+)", text)
                        raise QueryError(f"ServerQuery {command.split()[0]} refused ({code[1] if code else 'unknown'})")
                    return rows("|".join(payload))
                if text and "=" in text:
                    payload.append(text)
            raise QueryError("Incomplete or oversized ServerQuery response")

        name, password = escape(config["user"]), escape(config["password"])
        call(f"login client_login_name={name} client_login_password={password}")
        call(f"use sid={config['sid']} client_nickname=MPQuery-{secrets.token_hex(6)}")
        yield call
