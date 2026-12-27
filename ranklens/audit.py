"""Transparent on-page audit rules and weighted scoring for RankLens.

Every point comes from a named check with observable evidence.  The rules are
heuristics for editorial prioritisation — they are not Google ranking factors.
"""

from __future__ import annotations

import json
import re
from typing import Callable
from urllib.parse import urljoin, urlsplit

from . import __version__
from .extractor import extract_page
from .textutil import (
    contains_keyword,
    count_keyword,
    display_width,
    normalize_space,
    percent,
    snippet,
    word_units,
)

CATEGORIES: list[dict] = [
    {"id": "content", "label": "内容与关键词", "weight": 25, "blurb": "主题覆盖、深度、可读性与扫描性"},
    {"id": "meta", "label": "标题与摘要", "weight": 15, "blurb": "搜索结果中的第一印象"},
    {"id": "structure", "label": "语义结构", "weight": 13, "blurb": "H1、标题层级、段落语义与语言"},
    {"id": "links_media", "label": "链接与媒体", "weight": 12, "blurb": "站内链接、锚文本与图片替代文本"},
    {"id": "technical", "label": "技术 SEO", "weight": 15, "blurb": "canonical、索引指令、Schema 与社交卡片"},
    {"id": "eeat", "label": "E-E-A-T 信任信号", "weight": 10, "blurb": "作者、日期与信任页面（启发式）"},
    {"id": "geo", "label": "GEO 可引用性", "weight": 10, "blurb": "生成式搜索中的直接回答、问答结构与证据线索"},
]
CATEGORY_BY_ID = {item["id"]: item for item in CATEGORIES}
HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
_BYLINE_RE = re.compile(
    r"^(?:作者|撰文|Written by)\s*[:：]\s*([^\n|｜·,，]{2,30})", re.IGNORECASE
)
_EN_BYLINE_RE = re.compile(
    r"^By\s+([A-Z][\w.-]+(?:\s+[A-Z][\w.-]+){1,2})(?:\s*[|·,–—-]|$)"
)
_CUE_RE = re.compile(
    r"^(?:tl;?\s*dr|核心结论|一句话结论|快速回答|直接回答|简答|结论先行|in short|"
    r"the short answer|quick answer|key takeaways?|bottom line)\s*(?:[:：\-—|]|$)",
    re.IGNORECASE,
)
_QUESTION_START_RE = re.compile(
    r"^(?:(?:什么|如何|怎么|怎样|为什么|为何|哪些|哪种|哪个|是否|能否|要不要|多少|多久)|"
    r"(?:who|what|when|where|why|how|which|can|should|is|are|does|do|will)\b)",
    re.IGNORECASE,
)
_NUMERIC_RE = re.compile(
    r"(?:[¥$€£]\s?\d[\d,.]*(?:\s*(?:万|亿|k|m|bn))?)|"
    r"(?:\d+(?:\.\d+)?\s*(?:%|％|倍|万|亿|千|百|个|项|天|周|个月|小时|分钟|秒|年|美元|元|次|人|家|条|页|GB|MB|ms))",
    re.IGNORECASE,
)
_GENERIC_ANCHORS = {
    "点击这里",
    "点这里",
    "这里",
    "点击",
    "了解更多",
    "阅读更多",
    "更多",
    "详情",
    "查看详情",
    "查看",
    "clickhere",
    "here",
    "learnmore",
    "readmore",
    "more",
    "this",
    "viewmore",
}
_TRUST_PATTERNS: list[tuple[str, str, re.Pattern, re.Pattern]] = [
    (
        "about",
        "关于/团队",
        re.compile(r"(?:^|[/_.-])(?:about(?:-us)?|company|team|editorial|who-we-are|authors?)(?:$|[/_.?#-])", re.I),
        re.compile(r"^(?:关于我们|关于|团队|编辑团队|编辑部|公司介绍|about(?: us)?|our team|company)$", re.I),
    ),
    (
        "contact",
        "联系",
        re.compile(r"(?:^|[/_.-])(?:contact(?:-us)?|support|consult)(?:$|[/_.?#-])", re.I),
        re.compile(r"^(?:联系我们|联系|咨询|contact(?: us)?)$", re.I),
    ),
    (
        "policy",
        "隐私/条款/纠错",
        re.compile(
            r"(?:^|[/_.-])(?:privacy|terms|editorial-policy|corrections?|fact-check)(?:$|[/_.?#-])",
            re.I,
        ),
        re.compile(
            r"^(?:隐私政策|隐私条款|服务条款|使用条款|纠错|更正|编辑政策|privacy(?: policy)?|terms(?: of (?:use|service))?|editorial policy|corrections?)$",
            re.I,
        ),
    ),
]


def _walk_dicts(value: object):
    if isinstance(value, list):
        for item in value:
            yield from _walk_dicts(item)
    elif isinstance(value, dict):
        yield value
        for child in value.values():
            if isinstance(child, (dict, list)):
                yield from _walk_dicts(child)


def _names(value: object) -> list[str]:
    names: list[str] = []
    if isinstance(value, str):
        if value.strip():
            names.append(value.strip())
    elif isinstance(value, dict):
        name = value.get("name")
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    elif isinstance(value, list):
        for item in value:
            names.extend(_names(item))
    return names


def _unique_strings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            out.append(value)
    return out


def _canonical_href(link_tags: list[dict]) -> tuple[str | None, int]:
    found = [tag["href"] for tag in link_tags if "canonical" in tag["rel"].split()]
    return (found[0] if found else None), len(found)


def _meta_value(page: dict, key: str) -> str | None:
    key = key.casefold()
    for bucket_name in ("meta_by_property", "meta_by_name"):
        value = page[bucket_name].get(key)
        if value is not None:
            return value
    return None


def _usable_base(base_url: str | None, base_href: str) -> str | None:
    base: str | None = None
    if base_url and base_url.strip():
        candidate = base_url.strip()
        parsed = urlsplit(candidate)
        if parsed.scheme.lower() in {"http", "https"} and parsed.hostname:
            base = candidate
    if base_href:
        if base is None:
            parsed = urlsplit(base_href)
            if parsed.scheme.lower() in {"http", "https"} and parsed.hostname:
                base = base_href
        else:
            base = urljoin(base, base_href)
    return base


def _site_key(host: str) -> str:
    return host.lower().removeprefix("www.")


def _normalize_link_target(url: str) -> str:
    parsed = urlsplit(url)
    # Drop the fragment; keep path/query exactly as authored.
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{parsed.path or '/'}" + (
        f"?{parsed.query}" if parsed.query else ""
    )


def _classify_links(anchors: list[dict], base: str | None) -> dict:
    internal: list[dict] = []
    external: list[dict] = []
    ignored = 0
    unknown = 0
    base_host = urlsplit(base).hostname if base else None
    for anchor in anchors:
        href = (anchor.get("href") or "").strip()
        lowered = href.casefold()
        if not href or href.startswith("#") or lowered.startswith(
            ("javascript:", "mailto:", "tel:", "data:", "blob:")
        ):
            ignored += 1
            continue
        if not base or not base_host:
            unknown += 1
            continue
        try:
            absolute = urljoin(base, href)
            parsed = urlsplit(absolute)
        except ValueError:
            ignored += 1
            continue
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            ignored += 1
            continue
        record = {
            "href": href,
            "url": _normalize_link_target(absolute),
            "text": normalize_space(anchor.get("text")),
            "host": parsed.hostname.lower(),
            "rel": anchor.get("rel", ""),
            "in_content": bool(anchor.get("content")),
        }
        if _site_key(parsed.hostname) == _site_key(base_host):
            internal.append(record)
        else:
            external.append(record)
    return {
        "classified": bool(base),
        "base_url": base,
        "internal": internal,
        "external": external,
        "ignored": ignored,
        "unknown": unknown,
    }


def _anchor_key(text: str) -> str:
    return re.sub(r"[\s，。.!！?？>→»…·|｜:：\-—]+", "", text.casefold())


def _is_question_heading(text: str) -> bool:
    clean = normalize_space(text)
    if not clean:
        return False
    if clean.endswith(("?", "？")):
        return True
    # A heading such as "怎么衡量：盯住 3 个先行指标" is a statement-style
    # section title, not a question, even though it starts with an
    # interrogative word.
    if "：" in clean or ":" in clean:
        return False
    return bool(_QUESTION_START_RE.match(clean))


def _join_human(items: list[str], limit: int = 4) -> str:
    shown = items[:limit]
    suffix = " 等" if len(items) > limit else ""
    return "、".join(shown) + suffix


def _keywords_fact(keywords: list[str], page: dict, word_count: int) -> list[dict]:
    h1_text = " ".join(h["text"] for h in page["headings"] if h["level"] == 1)
    stats: list[dict] = []
    for keyword in keywords:
        body_count = count_keyword(page["main_text"], keyword)
        units = word_units(keyword)
        density = round(100.0 * body_count * units / word_count, 2) if word_count else 0.0
        first_index = page["main_text"].casefold().find(keyword.casefold())
        first_position = (
            word_units(page["main_text"][:first_index]) if first_index >= 0 else None
        )
        stats.append(
            {
                "keyword": keyword,
                "in_title": contains_keyword(page["title"], keyword),
                "title_count": count_keyword(page["title"], keyword),
                "in_meta": contains_keyword(page["meta_by_name"].get("description"), keyword),
                "meta_count": count_keyword(page["meta_by_name"].get("description"), keyword),
                "in_h1": contains_keyword(h1_text, keyword),
                "h1_count": sum(
                    count_keyword(h["text"], keyword)
                    for h in page["headings"]
                    if h["level"] == 1
                ),
                "body_count": body_count,
                "density_percent": density,
                "first_body_position_words": first_position,
            }
        )
    return stats


def _readability(blocks: list[dict], main_text: str) -> dict:
    paragraphs = [
        b["text"]
        for b in blocks
        if b["tag"] in {"p", "li", "blockquote", "dd", "dt", "figcaption"}
        and word_units(b["text"]) >= 8
    ]
    if not paragraphs and main_text:
        paragraphs = [main_text]
    if not paragraphs:
        return {
            "score": 0,
            "average_sentence_units": 0.0,
            "average_paragraph_units": 0.0,
            "paragraph_count": 0,
            "sentence_count": 0,
        }
    sentence_text = "。".join(paragraphs)
    raw_sentences = re.split(r"[。！？!?；;]+|[.](?=\s|$)", sentence_text)
    sentences = [normalize_space(s) for s in raw_sentences if word_units(s) >= 2]
    if not sentences:
        sentences = [normalize_space(sentence_text)]
    avg_sentence = sum(word_units(s) for s in sentences) / max(1, len(sentences))
    para_lengths = [word_units(p) for p in paragraphs]
    avg_para = sum(para_lengths) / max(1, len(para_lengths))
    sentence_score = 100.0 if avg_sentence <= 28 else max(0.0, 100.0 - (avg_sentence - 28) * 3.0)
    para_score = 100.0 if avg_para <= 140 else max(15.0, 100.0 - (avg_para - 140) * 0.35)
    score = round(0.6 * sentence_score + 0.4 * para_score)
    return {
        "score": int(max(0, min(100, score))),
        "average_sentence_units": round(avg_sentence, 1),
        "average_paragraph_units": round(avg_para, 1),
        "paragraph_count": len(paragraphs),
        "sentence_count": len(sentences),
    }


def _people_and_dates(page: dict, blocks: list[dict]) -> dict:
    author_sources: list[str] = []
    author_names: list[str] = []
    date_sources: list[str] = []
    published_iso: str | None = None
    modified_iso: str | None = None

    for key, label in (("author", "meta[name=author]"), ("article:author", "meta[property=article:author]")):
        for bucket_name, bucket_label in (("meta_by_name", "name"), ("meta_by_property", "property")):
            value = page[bucket_name].get(key)
            if value:
                author_sources.append(f"{label}：{snippet(value, 70)}")
                if key == "author" and not re.match(r"^https?://", value, re.I):
                    author_names.append(value)
                break

    for anchor in page["anchors"]:
        if "author" in anchor.get("rel", "").split():
            label = normalize_space(anchor.get("text")) or anchor.get("href", "")
            if label:
                author_sources.append(f"rel=author 链接：{snippet(label, 70)}")
                if anchor.get("text"):
                    author_names.append(normalize_space(anchor["text"]))

    for node in _walk_dicts(page["jsonld_nodes"]):
        for key in ("author", "creator"):
            if key in node:
                for name in _names(node[key]):
                    author_sources.append(f"JSON-LD {key}：{snippet(name, 70)}")
                    author_names.append(name)
        for key, label in (
            ("datePublished", "JSON-LD datePublished"),
            ("dateModified", "JSON-LD dateModified"),
            ("uploadDate", "JSON-LD uploadDate"),
        ):
            value = node.get(key)
            if isinstance(value, str) and value.strip():
                date_sources.append(f"{label}：{value.strip()}")
                if key == "datePublished" and published_iso is None:
                    published_iso = value.strip()
                if key == "dateModified" and modified_iso is None:
                    modified_iso = value.strip()

    visible_blocks = [b["text"] for b in blocks if b["tag"] not in HEADING_TAGS][:10]
    for text in visible_blocks:
        match = _BYLINE_RE.match(text) or _EN_BYLINE_RE.match(text)
        if match:
            name = normalize_space(match.group(1)).rstrip("。.!！")
            if name:
                author_sources.append(f"页面署名字段：{snippet(text, 80)}")
                author_names.append(name)
                break

    for key, label in (
        ("article:published_time", "article:published_time"),
        ("article:modified_time", "article:modified_time"),
        ("og:updated_time", "og:updated_time"),
        ("datepublished", "meta datePublished"),
        ("datemodified", "meta dateModified"),
        ("date", "meta date"),
    ):
        value = _meta_value(page, key)
        if value:
            date_sources.append(f"{label}：{snippet(value, 80)}")
            if key == "article:published_time" and published_iso is None:
                published_iso = value.strip()
            if key == "article:modified_time" and modified_iso is None:
                modified_iso = value.strip()

    for item in page["times"]:
        value = item.get("datetime") or item.get("text")
        if value:
            date_sources.append(f"<time>：{snippet(value, 80)}")

    trust: dict[str, dict] = {}
    for anchor in page["anchors"]:
        href = (anchor.get("href") or "").strip()
        text = normalize_space(anchor.get("text"))
        if not href:
            continue
        for tid, label, href_re, text_re in _TRUST_PATTERNS:
            if tid in trust:
                continue
            if href_re.search(href) or text_re.match(text):
                trust[tid] = {"label": label, "text": snippet(text, 40), "href": snippet(href, 100)}
                break

    return {
        "authors": _unique_strings(author_sources),
        "author_name": _unique_strings(author_names)[0] if author_names else None,
        "dates": _unique_strings(date_sources),
        "observed_published": published_iso,
        "observed_modified": modified_iso,
        "trust_links": trust,
    }


def _geo_facts(blocks: list[dict], headings: list[dict], main_text: str) -> dict:
    quick_answer: dict | None = None
    for index, block in enumerate(blocks):
        if index > 10:
            break
        text = block["text"]
        if block["tag"] not in HEADING_TAGS and _CUE_RE.match(text):
            units = word_units(text)
            if 15 <= units <= 320:
                quick_answer = {
                    "found": True,
                    "kind": "cue",
                    "text": snippet(text, 240),
                    "label": f"开头直接回答块（{units} 个内容单位）",
                }
                break
        if block["tag"] in {"h2", "h3"} and _is_question_heading(text):
            following = None
            for candidate in blocks[index + 1 : index + 4]:
                if candidate["tag"] not in HEADING_TAGS:
                    following = candidate["text"]
                    break
            if following is not None:
                units = word_units(following)
                if 15 <= units <= 300:
                    quick_answer = {
                        "found": True,
                        "kind": "question",
                        "text": snippet(following, 240),
                        "label": f"问句小标题「{snippet(text, 48)}」后的直接回答（{units} 个内容单位）",
                    }
                    break
    question_headings = [
        h["text"]
        for h in headings
        if 2 <= h["level"] <= 4 and _is_question_heading(h["text"])
    ]
    numeric_matches = list(_NUMERIC_RE.finditer(main_text))
    numeric_examples: list[str] = []
    for match in numeric_matches:
        left = max(0, match.start() - 14)
        right = min(len(main_text), match.end() + 14)
        example = normalize_space(main_text[left:right])
        if example not in numeric_examples:
            numeric_examples.append(example)
        if len(numeric_examples) >= 4:
            break
    return {
        "quick_answer": quick_answer or {"found": False, "kind": None, "text": "", "label": ""},
        "question_headings": question_headings,
        "numeric_mentions": len(numeric_matches),
        "numeric_examples": numeric_examples,
    }


def analyze_page(
    html: str,
    keywords: list[str] | None = None,
    base_url: str | None = None,
    source_type: str = "html",
) -> dict:
    """Run extraction, checks and scoring.  Brief/plan/exports are added in engine."""

    keywords = [normalize_space(k) for k in (keywords or []) if normalize_space(k)]
    page = extract_page(html or "")
    primary = keywords[0] if keywords else None
    title = page["title"]
    meta_description = page["meta_by_name"].get("description", "")
    headings = page["headings"]
    h1s = [h["text"] for h in headings if h["level"] == 1]
    h2s = [h for h in headings if h["level"] == 2]
    main_text = page["main_text"]
    blocks = page["blocks"]
    word_count = page["word_count"]
    links = _classify_links(page["anchors"], _usable_base(base_url, page["base_href"]))
    keyword_stats = _keywords_fact(keywords, page, word_count)
    readability = _readability(blocks, main_text)
    people = _people_and_dates(page, blocks)
    geo = _geo_facts(blocks, headings, main_text)
    jsonld_types = page["jsonld_types"]
    jsonld_errors = page["jsonld_errors"]
    checks: list[dict] = []
    order = 0

    def add(
        cid: str,
        category: str,
        title_text: str,
        max_points: int,
        status: str,
        points: int,
        evidence: list[str],
        recommendation: str,
        impact: str,
        acceptance: str,
        fail_priority: str = "P1",
        warn_priority: str = "P2",
    ) -> None:
        nonlocal order
        if status not in {"pass", "warn", "fail", "na"}:
            raise ValueError(f"invalid status {status}")
        applicable = status != "na"
        if not applicable:
            points = 0
        elif status == "pass":
            points = max_points
        elif status == "fail":
            points = 0
        if not 0 <= points <= max_points:
            raise ValueError(f"points out of range for {cid}: {points}/{max_points}")
        priority = None
        if status == "fail":
            priority = fail_priority
        elif status == "warn":
            priority = warn_priority
        checks.append(
            {
                "id": cid,
                "category": category,
                "category_label": CATEGORY_BY_ID[category]["label"],
                "title": title_text,
                "status": status,
                "applicable": applicable,
                "points": points,
                "max_points": max_points,
                "evidence": [normalize_space(e) for e in evidence if normalize_space(e)],
                "recommendation": recommendation,
                "impact": impact,
                "acceptance": acceptance,
                "priority": priority,
                "_order": order,
            }
        )
        order += 1

    # ------------------------------------------------------------------ meta
    title_width = display_width(title)
    if title:
        title_evidence = [
            f"标题：{snippet(title, 120)}",
            f"显示宽度 {title_width}（中文按 2、西文按 1 估算），字符数 {len(title)}。",
        ]
        if page["title_count"] > 1:
            title_evidence.append(f"发现 {page['title_count']} 个 <title> 元素，建议只保留一个。")
        add(
            "title_present", "meta", "页面有可读的 <title>", 3, "pass", 3, title_evidence,
            "保留唯一且描述页面主题的标题。",
            "标题通常是搜索结果与 AI 摘要里最先出现的页面信息；缺失会让用户无法判断是否相关。",
            "页面仅有一个非空 <title>，并能概括页面主题。",
            fail_priority="P0",
        )
    else:
        fallback_name = snippet(h1s[0], 50) if h1s else "（页面没有 H1）"
        add(
            "title_present", "meta", "缺少页面 <title>", 3, "fail", 0,
            ["未找到非空的 <title> 文本。", f"可作为命名参考的已有 H1：{fallback_name}"],
            f"在 <head> 中添加唯一的 <title>，以主关键词开头并说明页面价值；可先测试：{_suggest_title_seed(primary, h1s, title)}。",
            "标题通常是搜索结果与 AI 摘要里最先出现的页面信息；缺失会让用户无法判断是否相关。",
            "页面仅有一个非空 <title>，并能概括页面主题。",
            fail_priority="P0",
        )
    if not title:
        tlen_status, tlen_points = "fail", 0
        tlen_evidence = ["没有标题文本，无法评估长度。"]
    elif 24 <= title_width <= 64:
        tlen_status, tlen_points = "pass", 4
        tlen_evidence = [f"标题显示宽度 {title_width}（字符数 {len(title)}），位于 24–64 的建议区间。"]
    elif 12 <= title_width <= 84:
        tlen_status, tlen_points = "warn", 2
        tlen_evidence = [f"标题显示宽度 {title_width}（字符数 {len(title)}），偏离 24–64 的建议区间。"]
    else:
        tlen_status, tlen_points = "fail", 0
        tlen_evidence = [f"标题显示宽度 {title_width}（字符数 {len(title)}），明显过短或过长。"]
    add(
        "title_length", "meta", "标题长度适合搜索结果展示", 4, tlen_status, tlen_points,
        tlen_evidence + [f"原标题：{snippet(title, 120) if title else '（无）'}"],
        "将标题显示宽度调整到约 24–64（中文约 12–32 字），把核心信息放在前半段。这是估算值，搜索引擎实际按像素截断。",
        "过短浪费展示机会，过长可能在结果页被截断，核心卖点看不全。",
        "标题显示宽度位于 24–64，且主关键词与页面价值在截断前可见。",
        fail_priority="P1",
    )

    meta_width = display_width(meta_description)
    if meta_description:
        add(
            "meta_present", "meta", "页面有 meta description", 2, "pass", 2,
            [f"摘要：{snippet(meta_description, 160)}", f"字符数 {len(meta_description)}，显示宽度 {meta_width}。"],
            "保留能概括页面价值、带有行动理由的摘要。",
            "摘要常被搜索结果用作展示文案，也帮助 AI 系统快速理解页面主张。",
            "meta description 非空，且不是关键词堆砌或模板占位文字。",
            fail_priority="P1",
        )
        if 120 <= meta_width <= 320:
            ml_status, ml_points = "pass", 3
            ml_evidence = [f"显示宽度 {meta_width}（字符数 {len(meta_description)}），位于 120–320 的建议区间。"]
        elif 70 <= meta_width <= 360:
            ml_status, ml_points = "warn", 1
            ml_evidence = [f"显示宽度 {meta_width}（字符数 {len(meta_description)}），偏离 120–320 的建议区间。"]
        else:
            ml_status, ml_points = "fail", 0
            ml_evidence = [f"显示宽度 {meta_width}（字符数 {len(meta_description)}），明显过短或过长。"]
        add(
            "meta_length", "meta", "摘要长度完整且不冗长", 3, ml_status, ml_points,
            ml_evidence + [f"原摘要：{snippet(meta_description, 180)}"],
            "把摘要调整到约 120–320 显示宽度（中文约 60–160 字），包含主关键词和具体阅读收益。",
            "摘要过长会被截断，过短则难以说明页面差异点。",
            "摘要显示宽度位于 120–320，主关键词自然出现，核心收益完整可见。",
            fail_priority="P2",
        )
    else:
        add(
            "meta_present", "meta", "缺少 meta description", 2, "fail", 0,
            ["未找到非空的 <meta name=\"description\">。"],
            f"补充一条 120–320 显示宽度的摘要，围绕「{primary or '页面主题'}」说明读者能获得什么。",
            "摘要常被搜索结果用作展示文案，也帮助 AI 系统快速理解页面主张。",
            "meta description 非空，且不是关键词堆砌或模板占位文字。",
            fail_priority="P1",
        )
        add(
            "meta_length", "meta", "摘要长度完整且不冗长", 3, "fail", 0,
            ["没有 description 文本，无法评估长度。"],
            "补充一条 120–320 显示宽度的摘要，先给结论或收益，再补充主题范围。",
            "摘要过长会被截断，过短则难以说明页面差异点。",
            "摘要显示宽度位于 120–320，主关键词自然出现，核心收益完整可见。",
            fail_priority="P2",
        )

    if primary is None:
        for cid, label, pts in (
            ("keyword_title", "标题命中主关键词", 3),
            ("keyword_h1", "H1 命中主关键词", 3),
            ("keyword_body", "正文自然使用主关键词", 4),
            ("keyword_meta", "摘要命中主关键词", 3),
        ):
            add(
                cid, "meta" if cid == "keyword_meta" else "content",
                label, pts, "na", 0, ["未提供目标关键词，本项不计分。"],
                "在关键词输入框中填写 1–3 个真实目标关键词后重新审计。",
                "关键词检查用于对照页面主题与目标查询，不是关键词密度排名公式。",
                "至少提供一个目标关键词后，该项产生可解释的结果。",
            )
    else:
        kt_ok = contains_keyword(title, primary)
        add(
            "keyword_title", "content", "标题命中主关键词", 3, "pass" if kt_ok else "fail", 3 if kt_ok else 0,
            [
                f"主关键词「{primary}」在标题中出现 {keyword_stats[0]['title_count']} 次。",
                f"标题：{snippet(title, 110) if title else '（无）'}",
            ],
            f"把「{primary}」自然放进标题前半段，同时保留页面独有的价值点；不要为命中而重复堆砌。",
            "用户与 AI 系统会依据标题快速判断页面是否对应查询意图。",
            f"标题包含「{primary}」，语义通顺且不堆砌。",
            fail_priority="P1",
        )
        km_ok = contains_keyword(meta_description, primary)
        add(
            "keyword_meta", "meta", "摘要命中主关键词", 3, "pass" if km_ok else "fail", 3 if km_ok else 0,
            [
                f"主关键词「{primary}」在 meta description 中出现 {keyword_stats[0]['meta_count']} 次。",
                f"摘要：{snippet(meta_description, 140) if meta_description else '（无）'}",
            ],
            f"在摘要中自然加入「{primary}」，并用一句话说明读者能得到的具体结果。",
            "摘要中的主题一致性有助于用户判断相关性；它不是直接排名加分项。",
            f"meta description 包含「{primary}」，且读起来像一句完整的话。",
            fail_priority="P2",
        )

    # ------------------------------------------------------------- structure
    h1_count = len(h1s)
    if h1_count == 1:
        add(
            "single_h1", "structure", "页面有且仅有一个 H1", 4, "pass", 4,
            [f"H1 × 1：{snippet(h1s[0], 110)}"],
            "保留唯一 H1，并在其中直接说明页面主题。",
            "清晰的 H1 帮助读者、搜索引擎和生成式系统确认页面主旨。",
            "页面恰好有一个非空 H1，且与 <title> 主题一致。",
            fail_priority="P1",
        )
    else:
        evidence = [f"检测到 H1 × {h1_count}。"]
        if h1s:
            evidence.append("H1 文本：" + "；".join(f"「{snippet(x, 50)}」" for x in h1s[:4]))
            recommendation = "合并为唯一 H1：保留最贴近页面主旨的一条，其余改为 H2 或样式化段落。"
        else:
            evidence.append("页面没有 <h1> 元素。")
            recommendation = f"在正文开头添加唯一的 H1，直接说明页面主题；可参考标题：{_suggest_title_seed(primary, h1s, title)}。"
        add(
            "single_h1", "structure", "H1 数量异常（应为 1 个）" if h1_count else "缺少 H1 主标题", 4, "fail", 0,
            evidence, recommendation,
            "清晰的 H1 帮助读者、搜索引擎和生成式系统确认页面主旨。",
            "页面恰好有一个非空 H1，且与 <title> 主题一致。",
            fail_priority="P1",
        )

    if primary is not None:
        kh_ok = contains_keyword(" ".join(h1s), primary)
        add(
            "keyword_h1", "content", "H1 命中主关键词", 3, "pass" if kh_ok else "fail", 3 if kh_ok else 0,
            [
                f"主关键词「{primary}」在 H1 中出现 {keyword_stats[0]['h1_count']} 次。",
                f"当前 H1：{'；'.join(snippet(x, 70) for x in h1s[:2]) if h1s else '（无）'}",
            ],
            f"让 H1 直接表达查询主题，例如把「{primary}」放在句首或冒号前；避免只写品牌口号。",
            "H1 与目标关键词的语义一致性，是判断页面是否回答目标查询的直接线索。",
            f"唯一 H1 包含「{primary}」，且与标题说的是同一件事。",
            fail_priority="P1",
        )

    skips: list[str] = []
    previous = 0
    for heading in headings:
        level = heading["level"]
        if previous and level > previous + 1:
            skips.append(f"H{previous} → H{level}：{snippet(heading['text'], 36)}")
        previous = level
    if not headings:
        add(
            "heading_hierarchy", "structure", "标题层级可循", 4, "fail", 0,
            ["未发现 H1–H6 标题元素，无法建立内容层级。"],
            "用 H1 定主旨，H2 分章节，H3 展开子问题；不要跳级，也不要用加粗段落代替标题。",
            "清晰的标题层级帮助读者扫读，也让提取式系统更容易切分内容。",
            "标题按 H1 → H2 → H3 递进，没有跳级或缺失中间层级。",
            fail_priority="P1",
        )
    else:
        sequence = " → ".join(f"H{h['level']}" for h in headings[:14])
        if not skips:
            status, points = "pass", 4
            evidence = [f"标题层级：{sequence}{' …' if len(headings) > 14 else ''}，未发现跳级。"]
        elif len(skips) == 1:
            status, points = "warn", 2
            evidence = [f"标题层级：{sequence}。", f"发现 1 处跳级：{skips[0]}。"]
        else:
            status, points = "fail", 0
            evidence = [f"标题层级：{sequence}。", f"发现 {len(skips)} 处跳级：{'；'.join(skips[:3])}。"]
        add(
            "heading_hierarchy", "structure", "标题层级可循", 4, status, points, evidence,
            "按 H1 → H2 → H3 调整顺序；将跳级标题降为上一级，或补上缺失的中间标题。",
            "清晰的标题层级帮助读者扫读，也让提取式系统更容易切分内容。",
            "标题按 H1 → H2 → H3 递进，没有跳级或缺失中间层级。",
            fail_priority="P1",
        )

    h2_count = len(h2s)
    h3_count = sum(1 for h in headings if h["level"] == 3)
    h2_examples = "、".join(f"「{snippet(h['text'], 26)}」" for h in h2s[:3]) or "无"
    if h2_count >= 3:
        add(
            "heading_coverage", "structure", "H2 覆盖主要子主题", 3, "pass", 3,
            [f"H2 × {h2_count}，H3 × {h3_count}；示例：{h2_examples}。"],
            "保持每个 H2 只解决一个子问题，并让顺序符合读者决策路径。",
            "充足且具体的 H2 能把长内容切成可扫描、可引用的答案单元。",
            "至少 3 个 H2，各自对应独立且具体的子主题。",
            fail_priority="P2",
        )
    elif h2_count >= 1:
        add(
            "heading_coverage", "structure", "H2 数量偏少，子主题拆解不足", 3, "warn", 1,
            [f"H2 × {h2_count}，H3 × {h3_count}；现有 H2：{h2_examples}。"],
            "把长段落按读者问题拆成 3–6 个 H2；每个 H2 下用 2–4 段或一个列表展开。",
            "充足且具体的 H2 能把长内容切成可扫描、可引用的答案单元。",
            "至少 3 个 H2，各自对应独立且具体的子主题。",
        )
    else:
        add(
            "heading_coverage", "structure", "缺少 H2 子标题", 3, "fail", 0,
            [f"H2 × 0；当前共检测到 {len(headings)} 个 H1–H6 标题。"],
            "按读者问题添加 3–6 个 H2，并用 H3 展开步骤、对比或常见疑问。",
            "充足且具体的 H2 能把长内容切成可扫描、可引用的答案单元。",
            "至少 3 个 H2，各自对应独立且具体的子主题。",
            fail_priority="P2",
        )

    lang = page["lang"]
    if lang and _LANG_RE.match(lang):
        add(
            "lang", "technical", "HTML 声明了有效语言", 2, "pass", 2,
            [f"<html lang=\"{lang}\">。"],
            "保留与页面主要语言一致的 BCP 47 语言标签。",
            "语言声明帮助浏览器、搜索与朗读工具正确处理内容。",
            "<html> 上有与正文主语言一致的 lang 属性，格式有效。",
            fail_priority="P2",
        )
    elif lang:
        add(
            "lang", "technical", "HTML 语言标签格式需检查", 2, "warn", 1,
            [f"<html lang=\"{lang}\"> 不是常见的 BCP 47 形式（如 zh-CN、en）。"],
            "改为页面主语言对应的标准标签，例如 zh-CN 或 en。",
            "语言声明帮助浏览器、搜索与朗读工具正确处理内容。",
            "<html> 上有与正文主语言一致的 lang 属性，格式有效。",
        )
    else:
        add(
            "lang", "technical", "缺少 <html lang> 声明", 2, "fail", 0,
            ["<html> 标签没有 lang 属性。"],
            "在 <html> 上声明页面主语言，例如 <html lang=\"zh-CN\">（按实际语言填写）。",
            "语言声明帮助浏览器、搜索与朗读工具正确处理内容。",
            "<html> 上有与正文主语言一致的 lang 属性，格式有效。",
            fail_priority="P2",
        )

    sem = page["semantic_counts"]
    sem_present = [f"{tag} × {count}" for tag, count in sem.items() if count]
    sem_total_other = sum(count for tag, count in sem.items() if tag not in {"main", "article"})
    if sem.get("main", 0) or sem.get("article", 0):
        add(
            "semantic_html", "structure", "使用语义化内容容器", 2, "pass", 2,
            ["检测到：" + "、".join(sem_present) + "。"],
            "确保 <main> 或 <article> 只包裹主体内容，导航与页脚不要混入。",
            "语义化容器让解析器更准确地区分正文与模板内容。",
            "正文位于 <main> 或 <article> 中，且导航/页脚不在其中。",
            fail_priority="P2",
        )
    elif sem_total_other >= 1:
        add(
            "semantic_html", "structure", "语义标签有限，正文边界不清晰", 2, "warn", 1,
            ["检测到：" + "、".join(sem_present) + "；未发现 <main> 或 <article>。"],
            "用 <main> 或 <article> 包裹主体内容，把导航、页脚移到容器之外。",
            "语义化容器让解析器更准确地区分正文与模板内容。",
            "正文位于 <main> 或 <article> 中，且导航/页脚不在其中。",
        )
    else:
        add(
            "semantic_html", "structure", "未使用语义化容器", 2, "fail", 0,
            ["未发现 main、article、section、nav、header、footer、aside 等语义标签。"],
            "用 <article> 或 <main> 包裹正文，并按需加入 section、nav、footer 等标签。",
            "语义化容器让解析器更准确地区分正文与模板内容。",
            "正文位于 <main> 或 <article> 中，且导航/页脚不在其中。",
            fail_priority="P2",
        )

    # ------------------------------------------------------------ content
    if primary is not None:
        stat = keyword_stats[0]
        if stat["body_count"] == 0:
            kb_status, kb_points = "fail", 0
            kb_evidence = [f"主关键词「{primary}」未出现在主体正文中（按不区分大小写的子串匹配）。"]
            kb_recommendation = f"在 H1、首段和至少一个 H2 中自然使用「{primary}」，并围绕它补充真实案例或步骤；不要生硬重复。"
        elif 0.2 <= stat["density_percent"] <= 3.0:
            kb_status, kb_points = "pass", 4
            kb_evidence = [f"「{primary}」在正文出现 {stat['body_count']} 次，密度约 {stat['density_percent']}%（中文按字、拉丁按词计）。"]
            kb_recommendation = "保持自然使用；关键词密度只是观察指标，不存在必须达到的排名阈值。"
        else:
            kb_status, kb_points = "warn", 2
            direction = "偏低" if stat["density_percent"] < 0.2 else "偏高，可能显得堆砌"
            kb_evidence = [f"「{primary}」在正文出现 {stat['body_count']} 次，密度约 {stat['density_percent']}%（{direction}）。"]
            kb_recommendation = (
                f"在开头、主要小节和结论中更自然地提及「{primary}」，可用同义表达补充语义。"
                if stat["density_percent"] < 0.2
                else "删减重复的关键词，改用代词、同义表达和具体例子。"
            )
        add(
            "keyword_body", "content", "正文自然使用主关键词", 4, kb_status, kb_points, kb_evidence,
            kb_recommendation,
            "正文是否真正围绕目标主题展开，比机械的关键词出现次数更重要。",
            f"「{primary}」在正文自然出现（建议密度约 0.2%–3.0%，仅作观察），且首段与结论不偏题。",
            fail_priority="P1",
        )

    if word_count >= 800:
        add(
            "content_depth", "content", "正文篇幅足以展开主题", 6, "pass", 6,
            [f"主体正文约 {word_count} 个内容单位（中文字符 + 拉丁词），段落/列表块 {len(blocks)} 个。"],
            "篇幅已达标，下一步检查每个小节是否提供具体步骤、例子或判断标准，而不是重复常识。",
            "短内容未必不好，但对多数竞争性主题而言，足够的篇幅才有空间覆盖子问题、证据与边界条件。",
            "正文 ≥ 800 个内容单位，且各 H2 下有具体信息而非重复铺垫。",
            fail_priority="P1",
        )
    elif word_count >= 400:
        add(
            "content_depth", "content", "正文内容偏薄", 6, "warn", 3,
            [f"主体正文约 {word_count} 个内容单位，低于 800 的充分展开参考线（400–799 为偏薄）。"],
            "优先补充读者真正需要的内容：步骤、示例、适用边界、对比与常见误区；不要为凑字数注水。",
            "短内容未必不好，但对多数竞争性主题而言，足够的篇幅才有空间覆盖子问题、证据与边界条件。",
            "正文 ≥ 800 个内容单位，且各 H2 下有具体信息而非重复铺垫。",
        )
    else:
        add(
            "content_depth", "content", "正文过短，主题难以充分展开", 6, "fail", 0,
            [f"主体正文仅约 {word_count} 个内容单位（不足 400），段落/列表块 {len(blocks)} 个。"],
            "先确认搜索意图，再按简报中的 H2 大纲补足独立小节；优先加入真实案例、步骤与可核验数据。",
            "极短正文通常难以覆盖查询的子问题与证据需求，用户也更容易返回搜索结果。",
            "正文 ≥ 800 个内容单位，且各 H2 下有具体信息而非重复铺垫。",
            fail_priority="P1",
        )

    rd_score = readability["score"]
    rd_evidence = [
        f"可读性代理分 {rd_score}/100；平均句长 {readability['average_sentence_units']} 个单位，"
        f"平均段长 {readability['average_paragraph_units']} 个单位；统计 {readability['paragraph_count']} 段、{readability['sentence_count']} 句。",
        "口径：平均句长（60%）+ 平均段长（40%）的启发式映射，不是 Flesch 等语言特定公式。",
    ]
    if rd_score >= 70:
        add(
            "readability", "content", "句子与段落长度适合扫读", 5, "pass", 5, rd_evidence,
            "保持短句与适中段落；每个 H2 下可穿插列表、表格或引用块。",
            "过长的句子与段落增加阅读负担，也不利于提取清晰的答案片段。",
            "代理分 ≥ 70，且抽查段落没有连续的大段密集文字。",
            fail_priority="P2",
        )
    elif rd_score >= 45:
        add(
            "readability", "content", "部分句子或段落偏长", 5, "warn", 2, rd_evidence,
            "把超过约 50 个单位的句子拆成两句；把超过约 200 个单位的段落按一个中心意思拆分。",
            "过长的句子与段落增加阅读负担，也不利于提取清晰的答案片段。",
            "代理分 ≥ 70，且抽查段落没有连续的大段密集文字。",
        )
    else:
        add(
            "readability", "content", "句子或段落过长，阅读负担高", 5, "fail", 0, rd_evidence,
            "将长句拆短，把大段文字按一个中心意思拆成 2–4 段；步骤类内容改用有序列表。",
            "过长的句子与段落增加阅读负担，也不利于提取清晰的答案片段。",
            "代理分 ≥ 70，且抽查段落没有连续的大段密集文字。",
            fail_priority="P2",
        )

    li_count = sum(1 for b in blocks if b["tag"] == "li")
    table_cells = sum(1 for b in blocks if b["tag"] in {"td", "th"})
    quote_count = sum(1 for b in blocks if b["tag"] == "blockquote")
    question_count = len(geo["question_headings"])
    scan_evidence = [
        f"H2 × {h2_count}、列表项 × {li_count}、表格单元格 × {table_cells}、引用块 × {quote_count}、问句小标题 × {question_count}。"
    ]
    if h2_count >= 2 and (li_count >= 2 or table_cells >= 2 or question_count >= 1):
        add(
            "scannability", "content", "内容有清晰的可扫描结构", 4, "pass", 4, scan_evidence,
            "继续保持：每个 H2 下用短段、列表、表格或问答组织信息。",
            "读者通常先扫读再决定是否细读；结构化的内容也更容易被答案引擎拆成独立片段。",
            "至少 2 个 H2，并配合列表、表格或问句小标题等结构化元素。",
            fail_priority="P2",
        )
    elif h2_count >= 1 and (li_count >= 1 or table_cells >= 1 or question_count >= 1):
        add(
            "scannability", "content", "可扫描结构不足", 4, "warn", 2, scan_evidence,
            "再拆分一个 H2，并把步骤改为有序列表、把对比改为表格或问答。",
            "读者通常先扫读再决定是否细读；结构化的内容也更容易被答案引擎拆成独立片段。",
            "至少 2 个 H2，并配合列表、表格或问句小标题等结构化元素。",
        )
    else:
        add(
            "scannability", "content", "缺少可扫描的结构元素", 4, "fail", 0, scan_evidence,
            "按 H2 拆分内容，至少加入一个列表、表格或问句小标题；避免整页都是连续段落。",
            "读者通常先扫读再决定是否细读；结构化的内容也更容易被答案引擎拆成独立片段。",
            "至少 2 个 H2，并配合列表、表格或问句小标题等结构化元素。",
            fail_priority="P2",
        )

    # ----------------------------------------------------------- links/media
    internal = links["internal"]
    unique_internal = _unique_strings([item["url"] for item in internal])
    external = links["external"]
    external_domains = _unique_strings([item["host"] for item in external])
    content_internal = [item for item in internal if item["in_content"]]
    unique_content_internal = _unique_strings([item["url"] for item in content_internal])
    internal_for_examples = sorted(internal, key=lambda item: not item["in_content"])
    external_for_examples = sorted(external, key=lambda item: not item["in_content"])
    internal_examples = [
        {"text": snippet(item["text"], 36) or "（空锚文本）", "url": item["url"]}
        for item in _first_unique_by_url(internal_for_examples, 5)
    ]
    external_examples = [
        {"text": snippet(item["text"], 36) or "（空锚文本）", "url": item["url"]}
        for item in _first_unique_by_url(external_for_examples, 5)
    ]
    if not links["classified"]:
        for cid, title_text, pts, cat in (
            ("link_depth", "站内链接数量", 5, "links_media"),
            ("descriptive_anchors", "内链锚文本具有描述性", 3, "links_media"),
        ):
            add(
                cid, cat, title_text, pts, "na", 0,
                ["未提供页面 URL，也没有绝对 <base href>，无法区分站内与站外链接；本项不计分。"],
                "粘贴 HTML 时在“页面原始 URL”中补充原页面地址，即可解析相对链接并评估站内链接与锚文本。",
                "内部链接帮助用户和爬虫发现相关内容；孤立的页面更难被理解与发现。",
                "提供页面 URL 后，该项产生可解释的结果。",
            )
    else:
        link_evidence = [
            f"站内链接 {len(internal)} 个，去重后 {len(unique_internal)} 个目标；其中位于正文容器（main/article）内的内链 {len(content_internal)} 个，去重后 {len(unique_content_internal)} 个目标；外链 {len(external)} 个，覆盖 {len(external_domains)} 个域名。"
        ]
        link_evidence.extend(
            f"站内示例：{item['text'] or '（空锚文本）'} → {item['url']}" for item in internal_examples[:3]
        )
        if not internal:
            link_evidence.append("页面没有可解析的站内 <a> 链接。")
        if len(unique_internal) >= 5:
            ld_status, ld_points = "pass", 5
        elif len(unique_internal) >= 2:
            ld_status, ld_points = "warn", 3
        else:
            ld_status, ld_points = "fail", 0
        add(
            "link_depth", "links_media", "页面提供足够的站内链接", 5, ld_status, ld_points, link_evidence,
            "在正文中为相关主题补充 3–5 个上下文内链，指向真正有帮助的站内页面；导航链接不能替代上下文内链。",
            "内部链接帮助用户和爬虫发现相关内容，也把页面接入网站的主题网络。",
            "至少 5 个去重后的站内链接目标，其中多数出现在正文语境中（本工具无法可靠区分导航与正文）。",
            fail_priority="P1",
        )
        internal_with_anchor = [item for item in internal if item["text"]]
        generic = [
            item for item in internal_with_anchor if _anchor_key(item["text"]) in _GENERIC_ANCHORS
        ]
        empty_anchor_count = len(internal) - len(internal_with_anchor)
        descriptive_count = len(internal_with_anchor) - len(generic)
        ratio = descriptive_count / len(internal) if internal else 0.0
        anchor_evidence = [
            f"内链锚文本：具描述性 {descriptive_count} / {len(internal)}（{round(ratio * 100)}%）；通用锚文本 {len(generic)} 个；空锚文本 {empty_anchor_count} 个。"
        ]
        if generic:
            anchor_evidence.append(
                "通用锚文本示例：" + "、".join(f"「{snippet(item['text'], 24)}」" for item in generic[:4])
            )
        if not internal:
            anchor_evidence.append("没有内链，无法形成描述性锚文本。")
        if internal and ratio >= 0.8:
            da_status, da_points = "pass", 3
        elif internal and ratio >= 0.5:
            da_status, da_points = "warn", 1
        else:
            da_status, da_points = "fail", 0
        add(
            "descriptive_anchors", "links_media", "内链锚文本具有描述性", 3, da_status, da_points, anchor_evidence,
            "把「点击这里」「了解更多」替换为链接目标的具体主题，例如「查看 B2B 内容日历模板」；同时补齐空锚文本。",
            "描述性锚文本让用户预知点击后的内容，也为搜索引擎提供目标页面的主题线索。",
            "至少 80% 的内链锚文本具体、可理解，且不存在「点击这里」等通用词。",
        )

    images = page["images"]
    if not images:
        add(
            "image_alt", "links_media", "图片替代文本覆盖", 4, "na", 0,
            ["页面未包含 <img> 元素，本项不计分。"],
            "如果后续加入信息性图片，请为其编写描述画面内容的 alt；纯装饰图片使用 alt=\"\"。",
            "替代文本帮助无法查看图片的用户理解内容，也为图片搜索提供语义线索。",
            "所有信息性 <img> 都有描述性 alt，装饰性图片使用空 alt 属性。",
        )
        image_stats = {"total": 0, "nonempty_alt": 0, "empty_alt": 0, "missing_alt": 0, "bad_examples": []}
    else:
        nonempty = sum(1 for i in images if i["alt"] is not None and normalize_space(i["alt"]))
        empty_attr = sum(1 for i in images if i["alt"] is not None and not normalize_space(i["alt"]))
        missing = len(images) - nonempty - empty_attr
        ratio = nonempty / len(images)
        bad_examples = [
            {"src": snippet(i["src"], 100) or "（无 src）", "issue": "缺少 alt 属性" if i["alt"] is None else "alt 为空"}
            for i in images
            if i["alt"] is None or not normalize_space(i["alt"])
        ][:4]
        image_evidence = [
            f"<img> 共 {len(images)} 个；非空 alt {nonempty} 个（{round(ratio * 100)}%）；空 alt 属性 {empty_attr} 个；缺少 alt 属性 {missing} 个。"
        ]
        image_evidence.extend(
            f"待处理示例：{item['src']}（{item['issue']}）" for item in bad_examples[:3]
        )
        if ratio >= 0.9:
            ia_status, ia_points = "pass", 4
        elif ratio >= 0.5:
            ia_status, ia_points = "warn", 2
        else:
            ia_status, ia_points = "fail", 0
        add(
            "image_alt", "links_media", "图片替代文本覆盖", 4, ia_status, ia_points, image_evidence,
            "为信息性图片补写具体 alt，描述画面主体与语境；纯装饰图片保留 alt=\"\"。不要把关键词硬塞进无关图片。",
            "替代文本帮助无法查看图片的用户理解内容，也为图片搜索提供语义线索。",
            "至少 90% 的 <img> 有非空且描述准确的 alt；装饰图片明确使用 alt=\"\"。",
            fail_priority="P2",
        )
        image_stats = {
            "total": len(images),
            "nonempty_alt": nonempty,
            "empty_alt": empty_attr,
            "missing_alt": missing,
            "bad_examples": bad_examples,
        }

    # ------------------------------------------------------------- technical
    canonical, canonical_count = _canonical_href(page["link_tags"])
    if canonical_count == 1 and canonical and re.match(r"^https?://", canonical, re.I):
        add(
            "canonical", "technical", "canonical 指向绝对 URL", 3, "pass", 3,
            [f"<link rel=\"canonical\" href=\"{snippet(canonical, 160)}\">。"],
            "确认 canonical 指向首选的规范 URL（通常为当前页自身），且不受跟踪参数影响。",
            "canonical 用于在存在多个 URL 版本时表达首选版本，减少重复与信号分散。",
            "页面有且仅有一个 canonical，指向可访问的绝对 http(s) URL，并与首选版本一致。",
            fail_priority="P1",
        )
    elif canonical_count == 1 and canonical:
        add(
            "canonical", "technical", "canonical 不是绝对 URL", 3, "warn", 1,
            [f"<link rel=\"canonical\" href=\"{snippet(canonical, 160)}\"> 为相对路径或非 http(s) 地址。"],
            "把 canonical 改为包含协议与主机名的绝对 URL，例如 https://www.example.com/page。",
            "canonical 用于在存在多个 URL 版本时表达首选版本，减少重复与信号分散。",
            "页面有且仅有一个 canonical，指向可访问的绝对 http(s) URL，并与首选版本一致。",
        )
    else:
        if canonical_count == 0:
            evidence = ["未找到 <link rel=\"canonical\">。"]
        else:
            canonical_values = [
                tag["href"] for tag in page["link_tags"] if "canonical" in tag["rel"].split()
            ]
            evidence = [
                f"检测到 {canonical_count} 个 canonical 标签，存在冲突。",
                "值：" + "；".join(snippet(value, 120) for value in canonical_values[:4]),
            ]
        add(
            "canonical", "technical", "缺少可用的 canonical", 3, "fail", 0, evidence,
            "在 <head> 添加一个指向首选规范 URL 的绝对 canonical；先确认分页、参数页与变体的 canonical 策略。",
            "canonical 用于在存在多个 URL 版本时表达首选版本，减少重复与信号分散。",
            "页面有且仅有一个 canonical，指向可访问的绝对 http(s) URL，并与首选版本一致。",
            fail_priority="P1",
        )

    robots_values = {key: page["meta_by_name"].get(key) for key in ("robots", "googlebot") if key in page["meta_by_name"]}
    robots_tokens: set[str] = set()
    for value in robots_values.values():
        robots_tokens.update(t for t in re.split(r"[,\s]+", (value or "").lower()) if t)
    robots_evidence = [
        "meta robots：" + (robots_values.get("robots") or "未设置") +
        ("；googlebot：" + robots_values["googlebot"] if "googlebot" in robots_values else "") + "。"
    ]
    if "noindex" in robots_tokens or "none" in robots_tokens:
        add(
            "robots_meta", "technical", "meta robots 阻止了页面被索引", 2, "fail", 0, robots_evidence,
            "如果该页面本应参与搜索，移除 noindex；把 meta robots 改为 index, follow，并重新审计线上页面。",
            "noindex 会明确要求搜索引擎不将该页放入索引，是内容可见性的阻断项。",
            "面向搜索的页面没有 noindex/none 指令，且修改后的线上 HTML 已重新审计。",
            fail_priority="P0",
        )
    elif "nofollow" in robots_tokens:
        add(
            "robots_meta", "technical", "meta robots 含 nofollow", 2, "warn", 1, robots_evidence,
            "确认是否需要让搜索引擎不跟踪本页链接；如果不需要，移除 nofollow。",
            "页面级 nofollow 会改变链接信号的传递方式，应确认这是有意设置。",
            "面向搜索的页面没有意外的 nofollow 指令。",
        )
    else:
        add(
            "robots_meta", "technical", "未被 meta robots 阻止索引", 2, "pass", 2,
            robots_evidence + ["注意：本工具只检查 HTML 中的 meta robots，不检查 robots.txt、X-Robots-Tag 或实际收录状态。"],
            "保持面向搜索的页面可索引；上线后用搜索引擎的网址检查工具核验实际状态。",
            "noindex 会明确要求搜索引擎不将该页放入索引，是内容可见性的阻断项。",
            "面向搜索的页面没有 noindex/none 指令，且修改后的线上 HTML 已重新审计。",
            fail_priority="P0",
        )

    viewport = page["meta_by_name"].get("viewport", "")
    if "width=device-width" in viewport.lower().replace(" ", ""):
        add(
            "viewport", "technical", "移动端 viewport 已配置", 2, "pass", 2,
            [f"<meta name=\"viewport\" content=\"{snippet(viewport, 100)}\">。"],
            "保留 width=device-width 与合理的 initial-scale；实际移动体验需另行人工测试。",
            "没有移动端 viewport 时，页面可能在手机上以桌面宽度缩放，影响阅读与交互。",
            "viewport 含 width=device-width，且页面在手机上可读、无需横向滚动。",
            fail_priority="P2",
        )
    elif viewport:
        add(
            "viewport", "technical", "viewport 配置不完整", 2, "warn", 1,
            [f"<meta name=\"viewport\" content=\"{snippet(viewport, 100)}\">，未包含 width=device-width。"],
            "把 viewport 设为 width=device-width, initial-scale=1，然后人工检查移动端排版。",
            "没有移动端 viewport 时，页面可能在手机上以桌面宽度缩放，影响阅读与交互。",
            "viewport 含 width=device-width，且页面在手机上可读、无需横向滚动。",
        )
    else:
        add(
            "viewport", "technical", "缺少移动端 viewport", 2, "fail", 0,
            ["未发现 <meta name=\"viewport\">。"],
            "在 <head> 加入 <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">，并人工测试移动端。",
            "没有移动端 viewport 时，页面可能在手机上以桌面宽度缩放，影响阅读与交互。",
            "viewport 含 width=device-width，且页面在手机上可读、无需横向滚动。",
            fail_priority="P2",
        )

    raw_jsonld = page["jsonld_raw_count"]
    if jsonld_types:
        sd_evidence = [
            "检测到 JSON-LD 类型：" + "、".join(jsonld_types) + f"（共 {raw_jsonld} 个 application/ld+json 块）。"
        ]
        if jsonld_errors:
            sd_evidence.append(f"仍有 {len(jsonld_errors)} 个块解析失败：" + "；".join(jsonld_errors[:2]))
            add(
                "structured_data", "technical", "JSON-LD 已存在但含解析错误", 3, "warn", 2, sd_evidence,
                "修复报错的 JSON-LD 块，确保每个块都是合法 JSON，并用 Schema.org 校验器与搜索引擎测试工具验证。",
                "结构化数据帮助机器理解实体、作者、问答与层级；错误语法可能导致整块被忽略。",
                "所有 JSON-LD 块均可解析，类型与页面实际内容一致，并通过官方校验工具。",
                fail_priority="P2",
            )
        else:
            add(
                "structured_data", "technical", "存在可解析的 JSON-LD", 3, "pass", 3,
                sd_evidence + ["注意：本工具只验证 JSON 语法与类型提取，不验证富媒体结果资格或属性完整性。"],
                "保留与可见内容一致的 Schema，并用官方工具核验必填属性；不要标记页面上不存在的问答或评分。",
                "结构化数据帮助机器理解实体、作者、问答与层级，但存在标记不等于一定获得富媒体结果。",
                "所有 JSON-LD 块均可解析，类型与页面实际内容一致，并通过官方校验工具。",
                fail_priority="P2",
            )
    elif raw_jsonld:
        add(
            "structured_data", "technical", "JSON-LD 无法解析或缺少 @type", 3, "warn", 1,
            [f"发现 {raw_jsonld} 个 application/ld+json 块，但没有提取到有效 @type。"]
            + ([f"解析错误：{jsonld_errors[0]}"] if jsonld_errors else []),
            "修正 JSON 语法并补上 @context 与 @type；从 Article、FAQPage、BreadcrumbList 等与可见内容匹配的类型开始。",
            "结构化数据帮助机器理解实体、作者、问答与层级；错误语法可能导致整块被忽略。",
            "所有 JSON-LD 块均可解析，类型与页面实际内容一致，并通过官方校验工具。",
        )
    else:
        add(
            "structured_data", "technical", "未发现 JSON-LD 结构化数据", 3, "fail", 0,
            ["页面没有可解析的 <script type=\"application/ld+json\">。"],
            "按页面类型添加 JSON-LD：文章可用 Article/BlogPosting，问答区可加 FAQPage，并考虑 BreadcrumbList；只标记真实存在的内容。",
            "结构化数据帮助机器理解实体、作者、问答与层级；缺失不会阻止索引，但会少一层语义说明。",
            "所有 JSON-LD 块均可解析，类型与页面实际内容一致，并通过官方校验工具。",
            fail_priority="P2",
        )

    og_keys = ["og:title", "og:description", "og:image"]
    og_present = {key: _meta_value(page, key) for key in og_keys}
    site_name = (
        _meta_value(page, "og:site_name")
        or page["meta_by_name"].get("application-name")
        or page["meta_by_name"].get("apple-mobile-web-app-title")
        or ""
    )
    og_count = sum(1 for value in og_present.values() if value)
    twitter_present = [
        key for key in ("twitter:card", "twitter:title", "twitter:description", "twitter:image") if _meta_value(page, key)
    ]
    social_evidence = [
        "Open Graph：" + "、".join(f"{key} {'✓' if og_present[key] else '✗'}" for key in og_keys) + "。"
    ]
    if any(og_present.values()):
        social_evidence.append(
            "已填写：" + "；".join(f"{key}={snippet(value, 60)}" for key, value in og_present.items() if value) + "。"
        )
    social_evidence.append(
        f"Twitter/X 标签：{len(twitter_present)} 项" + (f"（{'、'.join(twitter_present)}）" if twitter_present else "，未发现") + "。"
    )
    if og_count == 3:
        so_status, so_points = "pass", 3
    elif og_count >= 1:
        so_status, so_points = "warn", og_count
    else:
        so_status, so_points = "fail", 0
    add(
        "social_tags", "technical", "Open Graph 分享信息完整", 3, so_status, so_points, social_evidence,
        "补齐 og:title、og:description、og:image（建议 1200×630）并添加 twitter:card=summary_large_image；用分享预览工具抽查。",
        "完整的社交标签能让链接在聊天与社交平台分享时展示清晰的标题、摘要与封面。",
        "og:title、og:description、og:image 均非空，Twitter/X 卡片标签可用，且分享预览正常。",
        fail_priority="P2",
    )

    # ------------------------------------------------------------------ EEAT
    if people["authors"]:
        add(
            "author_signal", "eeat", "发现可见或结构化作者信号", 3, "pass", 3,
            people["authors"][:4] + ["这是启发式识别：检查 meta author、JSON-LD author、rel=author 与开头署名。"],
            "保留作者信息，并补充其与主题相关的资历、经历或编辑审核说明；不要虚构作者或资历。",
            "明确的作者与专业背景帮助读者判断内容是否可信，也为 E-E-A-T 提供可核验线索。",
            "页面明确展示作者姓名，并能链接到其真实资历、社交资料或编辑政策。",
            fail_priority="P2",
        )
    else:
        add(
            "author_signal", "eeat", "未发现明确的作者信号", 3, "fail", 0,
            ["未在 meta author、JSON-LD author、rel=author 链接或开头署名中发现作者信息。"],
            "在标题下或文末展示真实作者姓名与相关资历，并补充 meta author 与 JSON-LD author；如为机构署名，请说明编辑审核流程。",
            "明确的作者与专业背景帮助读者判断内容是否可信，也为 E-E-A-T 提供可核验线索。",
            "页面明确展示作者姓名，并能链接到其真实资历、社交资料或编辑政策。",
            fail_priority="P2",
        )

    if people["dates"]:
        add(
            "date_signal", "eeat", "页面包含发布或更新日期", 3, "pass", 3,
            people["dates"][:4] + ["日期新鲜度仍需与主题和事实变化速度对照，不能只看是否有日期。"],
            "保留真实发布/更新日期，并在正文显著位置展示“最后更新”；更新时同步 dateModified。",
            "清晰的日期帮助读者判断信息时效性，尤其是策略、工具与数据类主题。",
            "页面展示真实发布或最后更新日期，且与可见内容、JSON-LD/元数据一致。",
            fail_priority="P2",
        )
    else:
        add(
            "date_signal", "eeat", "未发现明确的发布或更新日期", 3, "fail", 0,
            ["未在 article:published_time、article:modified_time、JSON-LD 日期字段、<time> 或可见署名区发现日期。"],
            "在正文开头或文末显示真实的发布/最后更新日期，并同步 article:published_time、article:modified_time 或 JSON-LD 日期。",
            "清晰的日期帮助读者判断信息时效性，尤其是策略、工具与数据类主题。",
            "页面展示真实发布或最后更新日期，且与可见内容、JSON-LD/元数据一致。",
            fail_priority="P2",
        )

    trust = people["trust_links"]
    trust_count = len(trust)
    trust_evidence = [
        f"识别到 {trust_count}/3 类信任页面链接：" + (
            "；".join(f"{item['label']}「{item['text'] or item['href']}」" for item in trust.values()) if trust else "无"
        ) + "。",
        "启发式：按链接 URL 与锚文本匹配关于/团队、联系、隐私/条款/纠错；不验证这些页面是否真实可达或内容充分。",
    ]
    if trust_count >= 2:
        add(
            "trust_pages", "eeat", "提供关于、联系或政策类信任链接", 4, "pass", 4, trust_evidence,
            "确保这些页面可访问、信息真实，并在全站导航或页脚保持入口一致。",
            "关于、联系与隐私/纠错入口帮助用户确认“谁在发布、如何联系、如何纠错”。",
            "至少 2 类信任页面链接存在且真实可达，内容与站点主体一致。",
            fail_priority="P2",
        )
    elif trust_count == 1:
        add(
            "trust_pages", "eeat", "信任页面链接不足", 4, "warn", 2, trust_evidence,
            "补充至少一个缺失的信任入口（关于/团队、联系、隐私/条款/纠错），并确保信息真实、易于到达。",
            "关于、联系与隐私/纠错入口帮助用户确认“谁在发布、如何联系、如何纠错”。",
            "至少 2 类信任页面链接存在且真实可达，内容与站点主体一致。",
        )
    else:
        add(
            "trust_pages", "eeat", "未发现关于、联系或政策类链接", 4, "fail", 0, trust_evidence,
            "在页脚或正文中提供关于/团队、联系、隐私/纠错入口；这些页面必须真实可访问。",
            "关于、联系与隐私/纠错入口帮助用户确认“谁在发布、如何联系、如何纠错”。",
            "至少 2 类信任页面链接存在且真实可达，内容与站点主体一致。",
            fail_priority="P2",
        )

    # ------------------------------------------------------------------- GEO
    quick = geo["quick_answer"]
    if quick["found"]:
        add(
            "answer_first", "geo", "开头给出可直接引用的答案", 4, "pass", 4,
            [f"{quick['label']}：{quick['text']}"],
            "保持答案简洁，并在后续段落给出依据、例子与来源；内容更新时同步复核答案。",
            "生成式搜索更倾向于提取能独立回答问题的清晰片段。开头直接给结论，可提高被理解和引用的机会。",
            "开头 1–2 屏内有一个 80–200 字左右的直接回答块，先给结论，再给依据。",
            fail_priority="P2",
        )
    else:
        add(
            "answer_first", "geo", "开头缺少可直接引用的答案", 4, "fail", 0,
            ["在前 10 个内容块中，未发现带“快速回答/核心结论/TL;DR”等提示语的回答块，也未发现问句 H2/H3 后紧跟 15–300 个单位的回答。"],
            f"在 H1 后添加一个标为“快速回答”或“核心结论”的短段（约 80–200 字），用 2–3 句直接回答「{primary or '页面主题'}」并说明适用范围。",
            "生成式搜索更倾向于提取能独立回答问题的清晰片段。开头直接给结论，可提高被理解和引用的机会。",
            "开头 1–2 屏内有一个 80–200 字左右的直接回答块，先给结论，再给依据。",
            fail_priority="P2",
        )

    faq_schema = "FAQPage" in jsonld_types
    question_total = len(geo["question_headings"])
    q_evidence = [
        f"问句 H2–H4 共 {question_total} 个" + (
            "：" + "；".join(f"「{snippet(q, 48)}」" for q in geo["question_headings"][:3]) if question_total else "。"
        ),
        f"FAQPage Schema：{'有' if faq_schema else '无'}。",
        "启发式：识别以问号结尾或以什么/如何/为什么/怎么等开头的 H2–H4。",
    ]
    if question_total >= 2 or (faq_schema and question_total >= 1):
        add(
            "qa_structure", "geo", "用问答结构覆盖读者疑问", 3, "pass", 3, q_evidence,
            "把每个问题写成具体的 H2 或 H3，紧跟 2–4 句直接回答；若使用 FAQPage Schema，必须与页面可见问答一致。",
            "问答结构对应真实的长尾提问，也让内容更容易被拆成独立答案单元。",
            "至少 2 个具体问句小标题，每个都有直接回答；如有 FAQPage Schema，与可见内容一致。",
            fail_priority="P2",
        )
    elif question_total == 1 or faq_schema:
        add(
            "qa_structure", "geo", "问答结构覆盖不足", 3, "warn", 1, q_evidence,
            "把读者最常问的 3–4 个问题写成 H2/H3，并在每个问题后紧跟直接回答；不要只添加 FAQ Schema 而没有可见问答。",
            "问答结构对应真实的长尾提问，也让内容更容易被拆成独立答案单元。",
            "至少 2 个具体问句小标题，每个都有直接回答；如有 FAQPage Schema，与可见内容一致。",
        )
    else:
        add(
            "qa_structure", "geo", "缺少问答结构", 3, "fail", 0, q_evidence,
            "增加“常见问题”小节，使用具体问句作为 H2/H3，并在每个问题后直接回答；问题应来自真实用户疑问，而不是占位词。",
            "问答结构对应真实的长尾提问，也让内容更容易被拆成独立答案单元。",
            "至少 2 个具体问句小标题，每个都有直接回答；如有 FAQPage Schema，与可见内容一致。",
            fail_priority="P2",
        )

    numeric_count = geo["numeric_mentions"]
    ext_evidence = [
        f"识别到 {len(external_domains)} 个外部链接域名" + (
            "（" + "、".join(external_domains[:5]) + "）" if external_domains else ""
        ) + f"，{len(external)} 个外链。",
        f"正文中的数字/量化表达 {numeric_count} 处" + (
            "，示例：" + "；".join(f"「{snippet(x, 46)}」" for x in geo["numeric_examples"][:3]) if numeric_count else ""
        ) + "。",
        "只检查“可核验线索”是否存在，不验证来源权威性或数据真伪；没有 URL 上下文时无法确认外链。",
    ]
    if len(external_domains) >= 2 and numeric_count >= 2:
        ev_status, ev_points = "pass", 3
    elif len(external_domains) >= 1 or numeric_count >= 2:
        ev_status, ev_points = "warn", 1
    else:
        ev_status, ev_points = "fail", 0
    add(
        "verifiable_evidence", "geo", "包含可核验的数据与外部来源线索", 3, ev_status, ev_points, ext_evidence,
        "为关键结论补上来源链接、数据口径与日期；至少有 2 个真正相关的外部来源，并确保数字与原文一致。",
        "可核验的数据、引用和外部来源能提升内容可信度，也增加被生成式系统引用的机会。",
        "关键数字/结论可追溯到可靠来源，正文至少包含 2 个相关外部来源链接与 2 处有出处的量化表达。",
        fail_priority="P2",
    )

    # --------------------------------------------------------------- score
    for category in CATEGORIES:
        category_checks = [c for c in checks if c["category"] == category["id"]]
        nominal = sum(c["max_points"] for c in category_checks)
        if nominal != category["weight"]:
            raise AssertionError(
                f"weight mismatch for {category['id']}: checks={nominal}, weight={category['weight']}"
            )
    applicable_checks = [c for c in checks if c["applicable"]]
    max_total = sum(c["max_points"] for c in applicable_checks)
    earned_total = sum(c["points"] for c in applicable_checks)
    score = round(100 * earned_total / max_total) if max_total else 0
    categories_out: list[dict] = []
    for category in CATEGORIES:
        cat_checks = [c for c in checks if c["category"] == category["id"]]
        cat_app_checks = [c for c in cat_checks if c["applicable"]]
        cat_max = sum(c["max_points"] for c in cat_app_checks)
        cat_earned = sum(c["points"] for c in cat_app_checks)
        cat_score = round(100 * cat_earned / cat_max) if cat_max else 0
        categories_out.append(
            {
                "id": category["id"],
                "label": category["label"],
                "blurb": category["blurb"],
                "weight": category["weight"],
                "earned": cat_earned,
                "applicable_points": cat_max,
                "score": cat_score,
                "passed": sum(1 for c in cat_checks if c["status"] == "pass"),
                "warned": sum(1 for c in cat_checks if c["status"] == "warn"),
                "failed": sum(1 for c in cat_checks if c["status"] == "fail"),
                "not_applicable": sum(1 for c in cat_checks if c["status"] == "na"),
            }
        )

    issues = _build_issues(checks, categories_out)
    counts = {
        "checks_total": len(checks),
        "passed": sum(1 for c in checks if c["status"] == "pass"),
        "warned": sum(1 for c in checks if c["status"] == "warn"),
        "failed": sum(1 for c in checks if c["status"] == "fail"),
        "not_applicable": sum(1 for c in checks if c["status"] == "na"),
        "P0": sum(1 for i in issues if i["priority"] == "P0"),
        "P1": sum(1 for i in issues if i["priority"] == "P1"),
        "P2": sum(1 for i in issues if i["priority"] == "P2"),
        "issues_total": len(issues),
    }
    if score >= 85:
        grade, grade_label = "A", "优秀"
        headline = "基础扎实，补齐少量细节即可放大内容效果。"
    elif score >= 70:
        grade, grade_label = "B", "良好"
        headline = "方向正确，优先处理高杠杆缺口。"
    elif score >= 50:
        grade, grade_label = "C", "待改进"
        headline = "存在明显短板，先关闭 P0/P1 问题。"
    else:
        grade, grade_label = "D", "亟需改进"
        headline = "基础缺口较多，建议按简报与 30 天计划系统重建。"
    strongest = max(categories_out, key=lambda c: c["score"]) if categories_out else None
    weakest = min(categories_out, key=lambda c: c["score"]) if categories_out else None
    top_fix = issues[0]["title"] if issues else None
    summary = {
        "score": score,
        "max_score": 100,
        "earned": earned_total,
        "applicable_points": max_total,
        "grade": grade,
        "grade_label": grade_label,
        "headline": headline,
        "top_fix": top_fix,
        "strongest_category": {"id": strongest["id"], "label": strongest["label"], "score": strongest["score"]} if strongest else None,
        "weakest_category": {"id": weakest["id"], "label": weakest["label"], "score": weakest["score"]} if weakest else None,
        "counts": counts,
    }

    facts = {
        "page": {
            "title": title,
            "title_chars": len(title),
            "title_width": title_width,
            "meta_description": meta_description,
            "meta_chars": len(meta_description),
            "meta_width": meta_width,
            "html_lang": lang,
            "canonical": canonical,
            "robots_meta": robots_values,
            "viewport": viewport,
            "h1s": h1s,
            "headings": headings[:200],
            "heading_counts": {
                f"h{level}": sum(1 for h in headings if h["level"] == level) for level in range(1, 7)
            },
            "word_count": word_count,
            "main_scope": page["main_scope"],
            "block_count": len(blocks),
            "readability": readability,
            "base_href": page["base_href"],
        },
        "keywords": keyword_stats,
        "links": {
            "classified": links["classified"],
            "base_url": links["base_url"],
            "internal_count": len(internal),
            "internal_unique": len(unique_internal),
            "internal_content_count": len(content_internal),
            "internal_content_unique": len(unique_content_internal),
            "external_count": len(external),
            "external_domains": external_domains,
            "internal_examples": internal_examples,
            "external_examples": external_examples,
            "generic_anchors": [snippet(item["text"], 30) for item in (generic if links["classified"] else [])][:5],
            "ignored": links["ignored"],
            "unknown": links["unknown"],
        },
        "images": image_stats,
        "structured_data": {
            "types": jsonld_types,
            "blocks": raw_jsonld,
            "errors": jsonld_errors,
        },
        "social": {
            "og": {key: value for key, value in og_present.items() if value},
            "site_name": site_name,
            "twitter": {key: _meta_value(page, key) for key in ("twitter:card", "twitter:title", "twitter:description", "twitter:image") if _meta_value(page, key)},
        },
        "eeat": {
            "author_sources": people["authors"],
            "author_name": people["author_name"],
            "date_sources": people["dates"],
            "observed_published": people["observed_published"],
            "observed_modified": people["observed_modified"],
            "trust_links": people["trust_links"],
        },
        "geo": {
            "quick_answer": geo["quick_answer"],
            "question_headings": geo["question_headings"],
            "has_faq_schema": faq_schema,
            "numeric_mentions": numeric_count,
            "numeric_examples": geo["numeric_examples"],
        },
    }
    for check in checks:
        check.pop("_order", None)
    return {
        "meta": {
            "tool": "RankLens",
            "version": __version__,
            "language": "zh-CN",
            "score_scale": "0-100",
            "disclaimer": "启发式内容审计，不预测或代表 Google/AI 平台排名与引用结果。",
        },
        "source": {"type": source_type, "input": keywords and "keywords-supplied" or "no-keywords"},
        "summary": summary,
        "categories": categories_out,
        "checks": checks,
        "issues": issues,
        "facts": facts,
    }


def _first_unique_by_url(items: list[dict], limit: int) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for item in items:
        if item["url"] in seen:
            continue
        seen.add(item["url"])
        out.append(item)
        if len(out) >= limit:
            break
    return out


def _suggest_title_seed(primary: str | None, h1s: list[str], title: str) -> str:
    """A small, deterministic seed used inside audit recommendations."""

    if primary:
        return primary
    if h1s:
        return snippet(h1s[0], 40)
    if title:
        return snippet(title, 40)
    return "页面主题"


def _build_issues(checks: list[dict], categories: list[dict]) -> list[dict]:
    rank = {"P0": 0, "P1": 1, "P2": 2}
    cat_order = {category["id"]: index for index, category in enumerate(CATEGORIES)}
    issues: list[dict] = []
    for index, check in enumerate(checks):
        if check["status"] not in {"warn", "fail"} or not check["priority"]:
            continue
        issues.append(
            {
                "id": check["id"],
                "priority": check["priority"],
                "category": check["category"],
                "category_label": check["category_label"],
                "title": check["title"],
                "status": check["status"],
                "points_lost": check["max_points"] - check["points"],
                "evidence": list(check["evidence"]),
                "why": check["impact"],
                "fix": check["recommendation"],
                "acceptance": check["acceptance"],
                "suggested_copy": None,
                "_index": index,
            }
        )
    issues.sort(
        key=lambda item: (
            rank.get(item["priority"], 9),
            -item["points_lost"],
            cat_order.get(item["category"], 9),
            item["_index"],
        )
    )
    for issue in issues:
        issue.pop("_index", None)
    return issues
