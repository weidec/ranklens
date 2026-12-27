"""Shared test helpers: a tiny HTML fixture server and HTTP client."""

from __future__ import annotations

import gzip
import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def fixture_page(base: str) -> str:
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>流程审计指南：让内容团队减少返工并提升交付质量</title>"
        '<meta name="description" content="流程审计指南帮助你找出内容生产中的重复审批、责任不清与标准缺失，并提供可以直接套用的检查清单、复盘方法和 30 天改进计划，让团队协作更清晰。">'
        f'<link rel="canonical" href="{base}/page">'
        "</head><body><main><article><h1>流程审计指南</h1>"
        "<p>快速回答：流程审计的核心是把重复审批、责任不清和标准缺失变成可追踪的改进项。本文用真实步骤说明如何在两周内完成一次审计，并给出检查清单与复盘方法。</p>"
        "<h2>流程审计要解决什么问题？</h2><p>先画出交付流程，标出等待时间最长的环节，再用一页清单记录证据。下面的步骤适合内容、设计与运营团队直接套用。</p>"
        "<h2>如何执行一次流程审计？</h2><p>第一步确定范围，第二步访谈执行者，第三步验证样本，最后和负责人确认优先级。每一步都留一份可复查的记录。</p>"
        "<h2>常见问题（FAQ）</h2><h3>流程审计需要多长时间？</h3><p>通常两到四周，取决于团队规模和可获取的记录。</p>"
        '<h3>审计结果要公开吗？</h3><p>建议先和参与者确认事实，再向团队公开改进项与负责人。</p>'
        "</article></main></body></html>"
    )


class FixtureHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "RankLensFixture/1.0"

    def log_message(self, format, *args):  # noqa: A002
        return

    def _send(self, status: int, body: bytes = b"", content_type: str | None = "text/html; charset=utf-8", extra: dict | None = None) -> None:
        self.send_response(status)
        if content_type is not None:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except OSError:
                pass

    def handle(self):
        try:
            super().handle()
        except OSError:
            # The timeout test intentionally disconnects while /slow is sleeping.
            pass

    def do_GET(self):  # noqa: N802
        base = self.server.base_url
        path = self.path.split("?", 1)[0]
        page = fixture_page(base).encode("utf-8")
        if path == "/page":
            self._send(200, page)
        elif path == "/redirect/0":
            self._send(200, page)
        elif path == "/redirect/1":
            self._send(302, b"", extra={"Location": "/page"})
        elif path.startswith("/redirect/"):
            try:
                remaining = int(path.rsplit("/", 1)[1])
            except ValueError:
                self._send(404, b"not found", "text/plain")
                return
            self._send(302, b"", extra={"Location": f"/redirect/{remaining - 1}"})
        elif path == "/loop":
            self._send(302, b"", extra={"Location": "/loop"})
        elif path == "/binary":
            self._send(200, b"\x89PNG\r\n\x1a\n", "image/png")
        elif path == "/big":
            self._send(200, b"<html><body>" + b"a" * 5000 + b"</body></html>")
        elif path == "/gzip":
            self._send(
                200,
                gzip.compress("<html><body><h1>压缩页面</h1></body></html>".encode("utf-8")),
                "text/html; charset=utf-8",
                {"Content-Encoding": "gzip"},
            )
        elif path == "/gbk":
            body = '<html><head><meta charset="gbk"></head><body><h1>中文编码测试</h1></body></html>'.encode("gbk")
            self._send(200, body, "text/html; charset=gbk")
        elif path == "/slow":
            time.sleep(0.5)
            self._send(200, page)
        elif path == "/empty":
            self._send(200, b"")
        elif path == "/notfound":
            self._send(404, b"missing", "text/plain")
        else:
            self._send(404, b"not found", "text/plain")


@contextmanager
def fixture_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    server.daemon_threads = True
    port = server.server_address[1]
    server.base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def http_request(method: str, url: str, payload: object | None = None, headers: dict | None = None, timeout: float = 8.0):
    """Return (status, headers, raw_body).  HTTP errors are returned, not raised."""

    body = None
    request_headers = dict(headers or {})
    if payload is not None:
        if isinstance(payload, (bytes, bytearray)):
            body = bytes(payload)
        elif isinstance(payload, str):
            body = payload.encode("utf-8")
        else:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
    request = Request(url, data=body, method=method, headers=request_headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read()
    except HTTPError as error:
        return error.code, dict(error.headers.items()), error.read()
