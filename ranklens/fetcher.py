"""Small, dependency-free HTTP(S) fetcher with SSRF protections.

Only public HTTP(S) pages are fetched by default.  Every hostname (including
redirect targets) is resolved first, every resolved address must be globally
routable, and the socket is pinned to the validated address.  Proxies from the
environment are intentionally ignored.
"""

from __future__ import annotations

import codecs
import http.client
import ipaddress
import re
import socket
import ssl
import zlib
from dataclasses import dataclass
from email.message import Message
from typing import Iterable
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from .config import Config

REDIRECT_STATUSES = {301, 302, 303, 307, 308}
HTML_MEDIA_TYPES = {"text/html", "application/xhtml+xml"}
USER_AGENT = "RankLens/1.0 (local SEO content audit; one-off fetch)"
_META_CHARSET_RE = re.compile(
    br'<meta[^>]+charset\s*=\s*["\']?\s*([a-zA-Z0-9._:-]+)', re.IGNORECASE
)


class FetchError(Exception):
    """A fetch failure with a stable machine-readable code."""

    def __init__(self, code: str, message: str, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status

    def to_dict(self) -> dict:
        payload = {"code": self.code, "message": self.message}
        if self.status is not None:
            payload["upstream_status"] = self.status
        return payload


@dataclass(frozen=True)
class FetchedPage:
    requested_url: str
    final_url: str
    status: int
    media_type: str
    charset: str
    bytes: int
    network_bytes: int
    redirects: int
    html: str


def validate_http_url(url: str, max_length: int = 2048) -> str:
    """Validate shape only (no DNS).  Returns the URL with a trimmed wrapper."""

    if not isinstance(url, str):
        raise FetchError("invalid_url", "网址必须是字符串。")
    candidate = url.strip()
    if not candidate:
        raise FetchError("invalid_url", "请输入一个公开的 http(s) 网址。")
    if len(candidate) > max_length:
        raise FetchError("invalid_url", f"网址过长（上限 {max_length} 个字符）。")
    if any(ord(ch) < 32 or ch.isspace() for ch in candidate):
        raise FetchError("invalid_url", "网址中不能包含空白或控制字符。")
    try:
        parsed = urlsplit(candidate)
    except ValueError as exc:
        raise FetchError("invalid_url", f"网址格式无法解析：{exc}") from exc
    if parsed.scheme.lower() not in {"http", "https"}:
        raise FetchError(
            "unsupported_scheme",
            "仅支持 http:// 或 https:// 开头；file://、ftp:// 等协议已拒绝。",
        )
    if not parsed.netloc or not parsed.hostname:
        raise FetchError("invalid_url", "网址缺少有效的主机名。")
    if parsed.username is not None or parsed.password is not None:
        raise FetchError("invalid_url", "出于安全考虑，不支持带用户名或密码的网址。")
    try:
        parsed.port  # noqa: B018 - property access validates the port range
    except ValueError as exc:
        raise FetchError("invalid_url", "网址端口无效（应为 1–65535）。") from exc
    return candidate


def _ascii_host(hostname: str) -> str:
    host = hostname.strip().rstrip(".")
    if not host or "%" in host:
        raise FetchError("invalid_url", "网址主机名无效。")
    try:
        if any(ord(ch) > 127 for ch in host):
            host = host.encode("idna").decode("ascii")
    except (UnicodeError, UnicodeDecodeError) as exc:
        raise FetchError("invalid_url", "网址中的国际化域名无法转换。") from exc
    return host.lower()


def _url_parts(url: str, max_length: int) -> tuple[str, str, int, str, str]:
    candidate = validate_http_url(url, max_length)
    parsed = urlsplit(candidate)
    scheme = parsed.scheme.lower()
    host = _ascii_host(parsed.hostname or "")
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    # http.client requires ASCII request targets.
    path = quote(path, safe="/%:@!$&'()*+,;=-._~")
    query = quote(parsed.query, safe="=&%/:?+@!$'()*,;-._~")
    target = path + (("?" + query) if query else "")
    return scheme, host, port, target, candidate


def _is_public_address(raw_ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(raw_ip.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or not addr.is_global
    )


def _resolve_and_check(host: str, port: int, allow_private: bool) -> str:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError("dns_error", f"无法解析主机 {host}，请检查网址或网络。") from exc
    except OSError as exc:
        raise FetchError("dns_error", f"解析主机 {host} 失败：{exc}") from exc
    ips: list[str] = []
    for info in infos:
        ip = str(info[4][0]).split("%", 1)[0]
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise FetchError("dns_error", f"主机 {host} 没有可用的 A/AAAA 记录。")
    if not allow_private:
        blocked = [ip for ip in ips if not _is_public_address(ip)]
        if blocked:
            raise FetchError(
                "blocked_host",
                "目标主机解析到私有、回环、链路本地或保留地址，已按 SSRF 防护策略阻止请求。",
            )
    return ips[0]


class _PinnedMixin:
    """Connect to the already-validated IP while keeping the real hostname."""

    _pinned_ip: str = ""

    def _connect_pinned(self) -> None:
        self.sock = socket.create_connection(
            (self._pinned_ip, self.port), self.timeout, self.source_address
        )
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass


class _PinnedHTTPConnection(_PinnedMixin, http.client.HTTPConnection):
    def __init__(self, host, port, pinned_ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        self._connect_pinned()


class _PinnedHTTPSConnection(_PinnedMixin, http.client.HTTPSConnection):
    def __init__(self, host, port, pinned_ip, timeout, context):
        super().__init__(host, port, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        self._connect_pinned()
        # Verify the certificate and send SNI for the original hostname, not
        # for the pinned IP address.
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)


def _parse_content_type(value: str | None) -> tuple[str, str | None]:
    msg = Message()
    msg["content-type"] = value or "application/octet-stream"
    return msg.get_content_type().lower(), msg.get_param("charset")


def _read_limited(resp: http.client.HTTPResponse, max_bytes: int) -> bytes:
    data = bytearray()
    while len(data) <= max_bytes:
        chunk = resp.read(min(65536, max_bytes + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > max_bytes:
            raise FetchError(
                "too_large", f"响应正文超过 {max_bytes} 字节上限，已停止读取。"
            )
    return bytes(data)


def _decompress_limited(raw: bytes, encoding: str, max_bytes: int) -> bytes:
    encoding = (encoding or "").strip().lower()
    if encoding in {"", "identity"}:
        return raw
    if encoding in {"gzip", "x-gzip"}:
        attempts: Iterable[tuple[str, int]] = (("gzip", 16 + zlib.MAX_WBITS),)
    elif encoding == "deflate":
        attempts = (("zlib", zlib.MAX_WBITS), ("raw-deflate", -zlib.MAX_WBITS))
    else:
        raise FetchError(
            "unsupported_encoding",
            f"服务器使用了不支持的 Content-Encoding：{encoding}。",
        )
    last_error: Exception | None = None
    for label, wbits in attempts:
        decompressor = zlib.decompressobj(wbits)
        try:
            out = decompressor.decompress(raw, max_bytes + 1)
        except zlib.error as exc:
            last_error = exc
            continue
        if len(out) > max_bytes or decompressor.unconsumed_tail:
            raise FetchError(
                "too_large", f"解压后的正文超过 {max_bytes} 字节上限，已停止解压。"
            )
        try:
            out += decompressor.flush(max_bytes + 1 - len(out))
        except zlib.error as exc:
            last_error = exc
            continue
        if len(out) > max_bytes:
            raise FetchError(
                "too_large", f"解压后的正文超过 {max_bytes} 字节上限，已停止解压。"
            )
        if not decompressor.eof:
            last_error = ValueError(f"incomplete {label} stream")
            continue
        return out
    raise FetchError("decode_failed", "响应压缩流损坏，无法解码。") from last_error


def _decode_html(data: bytes, header_charset: str | None) -> tuple[str, str]:
    candidates: list[str] = []
    if data.startswith(codecs.BOM_UTF8):
        candidates.append("utf-8-sig")
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        candidates.append("utf-16")
    if header_charset:
        candidates.append(header_charset.strip())
    sniff = _META_CHARSET_RE.search(data[:8192])
    if sniff:
        try:
            candidates.append(sniff.group(1).decode("ascii"))
        except UnicodeDecodeError:
            pass
    candidates.append("utf-8")
    seen: set[str] = set()
    for charset in candidates:
        if not charset or charset.lower() in seen:
            continue
        seen.add(charset.lower())
        try:
            codecs.lookup(charset)
            text = data.decode(charset)
        except (LookupError, UnicodeDecodeError):
            continue
        return text.lstrip("\ufeff"), charset
    return data.decode("utf-8", errors="replace").lstrip("\ufeff"), "utf-8 (replacement)"


class SafeFetcher:
    """Fetch one HTML page using explicit limits and SSRF checks."""

    def __init__(
        self,
        timeout: float = 8.0,
        max_bytes: int = 1_500_000,
        max_redirects: int = 5,
        allow_private_network: bool = False,
        max_url_length: int = 2048,
    ):
        self.timeout = float(timeout)
        self.max_bytes = int(max_bytes)
        self.max_redirects = int(max_redirects)
        self.allow_private_network = bool(allow_private_network)
        self.max_url_length = int(max_url_length)

    @classmethod
    def from_config(cls, config: Config) -> "SafeFetcher":
        return cls(
            timeout=config.fetch_timeout,
            max_bytes=config.max_fetch_bytes,
            max_redirects=config.max_redirects,
            allow_private_network=config.allow_private_network_for_tests,
            max_url_length=config.max_url_length,
        )

    def fetch(self, url: str) -> FetchedPage:
        requested_url = validate_http_url(url, self.max_url_length)
        current_url = requested_url
        redirects = 0
        context = ssl.create_default_context()

        while True:
            scheme, host, port, target, _candidate = _url_parts(
                current_url, self.max_url_length
            )
            pinned_ip = _resolve_and_check(host, port, self.allow_private_network)
            if scheme == "https":
                conn: http.client.HTTPConnection = _PinnedHTTPSConnection(
                    host, port, pinned_ip, self.timeout, context
                )
            else:
                conn = _PinnedHTTPConnection(host, port, pinned_ip, self.timeout)
            try:
                conn.request(
                    "GET",
                    target,
                    headers={
                        "User-Agent": USER_AGENT,
                        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
                        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
                        "Accept-Encoding": "gzip, deflate",
                        "Connection": "close",
                    },
                )
                resp = conn.getresponse()
                status = resp.status
                headers = {k.lower(): v for k, v in resp.getheaders()}
                if status in REDIRECT_STATUSES:
                    location = headers.get("location", "").strip()
                    if not location:
                        raise FetchError(
                            "invalid_redirect",
                            f"服务器返回 {status} 重定向，但没有 Location 响应头。",
                            status=status,
                        )
                    if redirects >= self.max_redirects:
                        raise FetchError(
                            "too_many_redirects",
                            f"重定向次数超过上限（{self.max_redirects} 次）。",
                        )
                    redirects += 1
                    current_url = urljoin(current_url, location)
                    continue
                if not 200 <= status < 300:
                    raise FetchError(
                        "http_error",
                        f"目标页面返回 HTTP {status}，无法审计。",
                        status=status,
                    )
                media_type, header_charset = _parse_content_type(
                    headers.get("content-type")
                )
                if media_type not in HTML_MEDIA_TYPES:
                    raise FetchError(
                        "unsupported_content_type",
                        f"目标不是 HTML 页面（Content-Type: {media_type}）。"
                        "本工具只审计 text/html 或 application/xhtml+xml。",
                    )
                raw = _read_limited(resp, self.max_bytes)
                if not raw:
                    raise FetchError("empty_body", "目标页面返回了空正文。")
                decoded = _decompress_limited(
                    raw, headers.get("content-encoding", ""), self.max_bytes
                )
                html, charset = _decode_html(decoded, header_charset)
                return FetchedPage(
                    requested_url=requested_url,
                    final_url=current_url,
                    status=status,
                    media_type=media_type,
                    charset=charset,
                    bytes=len(decoded),
                    network_bytes=len(raw),
                    redirects=redirects,
                    html=html,
                )
            except FetchError:
                raise
            except (socket.timeout, TimeoutError) as exc:
                raise FetchError(
                    "timeout",
                    f"请求超时（超过 {self.timeout:g} 秒）。目标站点可能较慢或不可达。",
                ) from exc
            except ssl.SSLError as exc:
                raise FetchError("tls_error", f"HTTPS 证书或握手校验失败：{exc}") from exc
            except (http.client.HTTPException, OSError, UnicodeError, ValueError) as exc:
                raise FetchError("network_error", f"请求目标页面失败：{exc}") from exc
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
