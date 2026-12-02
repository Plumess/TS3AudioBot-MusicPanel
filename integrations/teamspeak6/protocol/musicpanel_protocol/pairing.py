"""Validate MusicPanel addresses and establish pinned HTTPS connections."""

from hashlib import sha256
from hmac import compare_digest
from http.client import HTTPSConnection
import re
import ssl
from urllib.parse import urlsplit


SECRET = re.compile(r"[A-Za-z0-9_-]{43}")
CERT_PIN = re.compile(r"[a-f0-9]{64}")


def gateway_url(gateway):
    url = urlsplit(gateway)
    if (len(gateway) > 289 or any(ord(char) <= 32 or char == "\\" for char in gateway)
            or url.scheme != "https" or not url.hostname
            or url.username is not None or url.password is not None
            or url.path not in ("", "/", "/musicpanel", "/musicpanel/") or url.fragment or url.query
            or (url.port is not None and not 0 < url.port <= 65535)):
        raise ValueError("网关必须使用 HTTPS 地址")
    return url


def gateway_route(url, route):
    return url.path.rstrip("/") + "/v1/" + route


class PinnedHTTPS(HTTPSConnection):
    def __init__(self, url, pin, timeout):
        if not CERT_PIN.fullmatch(pin):
            raise ValueError("MusicPanel certificate fingerprint is invalid")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        # Trust the exact certificate announced by TeamSpeak, not the OS trust store.
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        super().__init__(url.hostname, url.port, timeout=timeout, context=context)
        self.pin = pin

    def connect(self):
        super().connect()
        certificate = self.sock.getpeercert(binary_form=True)
        if not certificate or not compare_digest(sha256(certificate).hexdigest(), self.pin):
            self.close()
            raise ssl.SSLCertVerificationError("MusicPanel certificate fingerprint mismatch")


def gateway_connection(url, pin=None, timeout=5):
    if pin is None:
        return HTTPSConnection(url.hostname, url.port, timeout=timeout)
    return PinnedHTTPS(url, pin, timeout)
