"""Dependency-free local HTTP server for RankLens."""

from __future__ import annotations

import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .config import Config
from .engine import DEMO_URL, EngineError, analyze_request
from .fetcher import FetchError

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

STATIC_ROUTES: dict[str, tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml; charset=utf-8"),
}
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)
BASE_SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
FETCH_ERROR_STATUS = {
    "invalid_url": 400,
    "unsupported_scheme": 400,
    "blocked_host": 403,
    "dns_error": 502,
    "timeout": 504,
    "too_large": 413,
    "unsupported_content_type": 422,
    "unsupported_encoding": 422,
    "too_many_redirects": 502,
    "http_error": 502,
    "tls_error": 502,
    "network_error": 502,
    "decode_failed": 502,
    "invalid_redirect": 502,
    "empty_body": 502,
}


class RankLensHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR can let a second process bind the same port.
    # Keep exclusive binds there so a busy port fails loudly instead of sharing.
    allow_reuse_address = os.name != "nt"
    config: Config
    fetcher: object | None = None


class RankLensHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "RankLens/" + __version__
    sys_version = ""
    server: RankLensHTTPServer

    def version_string(self) -> str:
        return self.server_version

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        # Keep the terminal quiet; errors are reported explicitly per request.
        return

    # -- response helpers -------------------------------------------------
    def _send(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        cache_control: str = "no-store",
        extra_headers: dict[str, str] | None = None,
        head_only: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        for key, value in BASE_SECURITY_HEADERS.items():
            self.send_header(key, value)
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if not head_only and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_json(self, status: int, payload: dict, *, head_only: bool = False, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", head_only=head_only, extra_headers=extra_headers)

    def _send_error_json(
        self,
        status: int,
        code: str,
        message: str,
        *,
        extra: dict | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        error: dict = {"code": code, "message": message}
        if extra:
            error.update(extra)
        self._send_json(status, {"error": error}, extra_headers=extra_headers)

    # -- GET / HEAD -------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        self._handle_get(head_only=False)

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle_get(head_only=True)

    def _handle_get(self, *, head_only: bool) -> None:
        path = urlsplit(self.path).path
        if path == "/api/health":
            payload = {
                "ok": True,
                "name": "RankLens",
                "version": __version__,
                "bind": "127.0.0.1",
                "config": self.server.config.public_dict(),
                "demo": {
                    "url": DEMO_URL,
                    "keywords": list(self.server.config.demo_keywords),
                    "fictional": True,
                },
            }
            self._send_json(200, payload, head_only=head_only)
            return
        if path.startswith("/api/"):
            self._send_error_json(404, "not_found", "未找到该 API 端点。")
            return
        route = STATIC_ROUTES.get(path)
        if route is None:
            self._send(
                404,
                b"Not Found",
                "text/plain; charset=utf-8",
                extra_headers={"X-Robots-Tag": "noindex"},
                head_only=head_only,
            )
            return
        filename, content_type = route
        # Routes are an explicit allow-list, so no request path ever becomes a
        # filesystem path.  Resolve anyway as a defensive check.
        target = (WEB_DIR / filename).resolve()
        if target.parent != WEB_DIR.resolve() or not target.is_file():
            self._send(404, b"Static asset missing", "text/plain; charset=utf-8", head_only=head_only)
            return
        try:
            body = target.read_bytes()
        except OSError:
            self._send(500, b"Static asset unavailable", "text/plain; charset=utf-8", head_only=head_only)
            return
        self._send(
            200,
            body,
            content_type,
            cache_control="no-cache",
            extra_headers={"X-Robots-Tag": "noindex, nofollow"},
            head_only=head_only,
        )

    # -- POST -------------------------------------------------------------
    def do_POST(self) -> None:  # noqa: N802
        def early_error(status: int, code: str, message: str, *, extra_headers: dict[str, str] | None = None) -> None:
            # The body may still be in flight; never reuse this connection.
            self.close_connection = True
            self._send_error_json(status, code, message, extra_headers=extra_headers)

        path = urlsplit(self.path).path
        if path != "/api/analyze":
            if path in STATIC_ROUTES or path == "/api/health":
                early_error(405, "method_not_allowed", "该资源只支持 GET。", extra_headers={"Allow": "GET, HEAD"})
            else:
                early_error(404, "not_found", "未找到该 API 端点。")
            return
        content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            early_error(
                415,
                "unsupported_media_type",
                "请求必须使用 Content-Type: application/json。",
            )
            return
        transfer_encoding = (self.headers.get("Transfer-Encoding") or "").strip()
        if transfer_encoding and transfer_encoding.lower() != "identity":
            early_error(400, "invalid_request", "不支持分块传输，请提供 Content-Length。")
            return
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            early_error(411, "length_required", "请求缺少 Content-Length。")
            return
        try:
            length = int(raw_length)
        except ValueError:
            early_error(400, "invalid_request", "Content-Length 必须是整数。")
            return
        if length < 0:
            early_error(400, "invalid_request", "Content-Length 不能为负数。")
            return
        if length > self.server.config.max_request_bytes:
            early_error(
                413,
                "request_too_large",
                f"请求体超过 {self.server.config.max_request_bytes} 字节上限。",
            )
            return
        try:
            raw_body = self.rfile.read(length) if length else b""
        except OSError:
            self._send_error_json(400, "invalid_request", "读取请求体失败。")
            return
        if len(raw_body) != length:
            self._send_error_json(400, "invalid_request", "请求体长度与 Content-Length 不一致。")
            return
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_error_json(400, "invalid_json", "请求体不是有效的 UTF-8 JSON。")
            return
        try:
            report = analyze_request(payload, self.server.config, fetcher=self.server.fetcher)
        except EngineError as exc:
            self._send_error_json(exc.status, exc.code, exc.message)
            return
        except FetchError as exc:
            extra = {"upstream_status": exc.status} if exc.status is not None else None
            self._send_error_json(
                FETCH_ERROR_STATUS.get(exc.code, 502), exc.code, exc.message, extra=extra
            )
            return
        except Exception:  # pragma: no cover - last-resort guard; printed locally
            traceback.print_exc(file=sys.stderr)
            self._send_error_json(
                500,
                "internal_error",
                "本地服务处理审计时出现异常，请查看启动终端中的错误日志后重试。",
            )
            return
        self._send_json(200, report)

    def do_PUT(self) -> None:  # noqa: N802
        self._send_error_json(405, "method_not_allowed", "仅支持 GET、HEAD 与 POST。", extra_headers={"Allow": "GET, HEAD, POST"})

    do_DELETE = do_PUT
    do_PATCH = do_PUT
    do_OPTIONS = do_PUT


def make_server(config: Config | None = None, fetcher: object | None = None) -> RankLensHTTPServer:
    """Create a server bound to 127.0.0.1.  ``config.port`` may be 0 for tests."""

    active_config = config or Config.from_env()
    if not 0 <= active_config.port <= 65535:
        raise ValueError("port must be between 0 and 65535")
    server = RankLensHTTPServer(("127.0.0.1", active_config.port), RankLensHandler)
    server.config = active_config
    server.fetcher = fetcher
    return server
