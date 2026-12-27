"""Request validation and report orchestration."""

from __future__ import annotations

import re
from pathlib import Path

from .audit import analyze_page
from .brief import generate_brief
from .config import Config
from .exporter import build_exports
from .fetcher import FetchError, SafeFetcher, validate_http_url
from .plan import build_plan
from .textutil import normalize_space, snippet

DEMO_URL = "https://beian.example/guides/b2b-content-marketing"
DEMO_LABEL = "B2B 内容营销完整指南｜北岸增长实验室（虚构演示）"
_DEMO_PATH = Path(__file__).resolve().parent / "demo" / "sample-page.html"


class EngineError(Exception):
    """Validation error that should be returned to the caller as JSON."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def normalize_keywords(value, config: Config | None = None) -> list[str]:
    config = config or Config()
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[,，;；\n\r]+", value)
    elif isinstance(value, list):
        parts = value
    else:
        raise EngineError("invalid_keywords", "keywords 必须是字符串或字符串数组。", 400)
    keywords: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if not isinstance(part, str):
            raise EngineError("invalid_keywords", "每个关键词都必须是字符串。", 400)
        clean = normalize_space(part)
        if not clean:
            continue
        if len(clean) > config.max_keyword_length:
            raise EngineError(
                "invalid_keywords",
                f"单个关键词不能超过 {config.max_keyword_length} 个字符：{snippet(clean, 80)}",
                400,
            )
        key = clean.casefold()
        if key in seen:
            continue
        seen.add(key)
        keywords.append(clean)
        if len(keywords) > config.max_keywords:
            raise EngineError(
                "invalid_keywords",
                f"最多提供 {config.max_keywords} 个关键词，请合并同义或长尾词后再试。",
                400,
            )
    return keywords


def load_demo_html() -> str:
    try:
        return _DEMO_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise EngineError("demo_unavailable", "内置演示页面读取失败，请确认仓库文件完整。", 500) from exc


def analyze_request(
    payload: object,
    config: Config | None = None,
    fetcher: SafeFetcher | None = None,
) -> dict:
    """Validate a JSON payload, run the audit and return the full report."""

    config = config or Config()
    if not isinstance(payload, dict):
        raise EngineError("invalid_request", "请求体必须是一个 JSON 对象。", 400)
    mode = payload.get("mode")
    if not isinstance(mode, str) or mode not in {"url", "html", "demo"}:
        raise EngineError("invalid_mode", "mode 必须是 url、html 或 demo。", 400)
    raw_keywords = payload.get("keywords", [])
    keywords = normalize_keywords(raw_keywords, config)
    if mode == "demo" and not keywords:
        keywords = normalize_keywords(list(config.demo_keywords), config)

    source: dict
    base_url: str | None
    if mode == "url":
        url_value = payload.get("url")
        if not isinstance(url_value, str):
            raise EngineError("invalid_url", "请提供要审计的公开网址（url 字段）。", 400)
        active_fetcher = fetcher or SafeFetcher.from_config(config)
        try:
            fetched = active_fetcher.fetch(url_value)
        except FetchError:
            raise
        html = fetched.html
        base_url = fetched.final_url
        source = {
            "type": "url",
            "input_url": fetched.requested_url,
            "final_url": fetched.final_url,
            "base_url": fetched.final_url,
            "status": fetched.status,
            "content_type": fetched.media_type,
            "charset": fetched.charset,
            "bytes": fetched.bytes,
            "network_bytes": fetched.network_bytes,
            "redirects": fetched.redirects,
            "label": fetched.final_url,
        }
    elif mode == "html":
        html = payload.get("html")
        if not isinstance(html, str):
            raise EngineError("invalid_html", "请粘贴要审计的 HTML 源码（html 字段）。", 400)
        if not html.strip():
            raise EngineError("empty_html", "HTML 内容为空，请粘贴页面源码后重试。", 422)
        size = len(html.encode("utf-8"))
        if size > config.max_raw_html_bytes:
            raise EngineError(
                "html_too_large",
                f"粘贴的 HTML 超过 {config.max_raw_html_bytes} 字节上限，请截取主体页面或改用 URL 模式。",
                413,
            )
        supplied_base = payload.get("base_url")
        if supplied_base is not None and not isinstance(supplied_base, str):
            raise EngineError("invalid_url", "base_url 必须是字符串。", 400)
        supplied_base = (supplied_base or "").strip()
        if supplied_base:
            try:
                supplied_base = validate_http_url(supplied_base, config.max_url_length)
            except FetchError as exc:
                raise EngineError("invalid_url", f"页面原始 URL 无效：{exc.message}", 400) from exc
        base_url = supplied_base or None
        source = {
            "type": "html",
            "input_url": None,
            "final_url": None,
            "base_url": base_url,
            "status": None,
            "content_type": "text/html (pasted)",
            "charset": "unicode",
            "bytes": size,
            "network_bytes": None,
            "redirects": 0,
            "label": base_url or "粘贴的 HTML",
        }
    else:  # demo
        html = load_demo_html()
        base_url = DEMO_URL
        source = {
            "type": "demo",
            "input_url": None,
            "final_url": DEMO_URL,
            "base_url": DEMO_URL,
            "status": None,
            "content_type": "text/html (bundled fixture)",
            "charset": "utf-8",
            "bytes": len(html.encode("utf-8")),
            "network_bytes": None,
            "redirects": 0,
            "label": DEMO_LABEL,
            "is_fictional": True,
        }

    report = analyze_page(html, keywords, base_url=base_url, source_type=mode)
    title = report["facts"]["page"]["title"]
    if mode != "demo" and title:
        source["label"] = title
    report["source"] = source
    brief = generate_brief(report["facts"], report["checks"], report["issues"], keywords, source)
    report["brief"] = brief
    plan = build_plan(report["summary"], report["issues"], report["facts"], brief)
    report["plan"] = plan
    report["exports"] = build_exports(report)
    return report
