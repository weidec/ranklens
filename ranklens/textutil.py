"""Deterministic text helpers shared by the audit and generators."""

from __future__ import annotations

import re
import unicodedata

_CJK_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]"
)
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_SPACE_RE = re.compile(r"\s+")


def normalize_space(text: str | None) -> str:
    return _SPACE_RE.sub(" ", text or "").strip()


def word_units(text: str) -> int:
    """Count CJK characters plus non-CJK alphanumeric word tokens.

    This is the single unit used for word count, keyword density, sentence
    length and paragraph length.  It is a transparent proxy, not a dictionary
    tokenizer.
    """

    if not text:
        return 0
    cjk_count = len(_CJK_RE.findall(text))
    remainder = _CJK_RE.sub(" ", text)
    return cjk_count + len(_WORD_RE.findall(remainder))


word_count = word_units


def display_width(text: str | None) -> int:
    """Rough SERP width: wide/full-width characters 2, others 1, combining 0."""

    width = 0
    for ch in text or "":
        if unicodedata.combining(ch):
            continue
        width += 2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1
    return width


def snippet(text: str | None, limit: int = 120) -> str:
    clean = normalize_space(text)
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def truncate_display(text: str, max_width: int, suffix: str = "…") -> str:
    clean = normalize_space(text)
    if display_width(clean) <= max_width:
        return clean
    budget = max(1, max_width - display_width(suffix))
    out: list[str] = []
    used = 0
    for ch in clean:
        w = display_width(ch)
        if used + w > budget:
            break
        out.append(ch)
        used += w
    return "".join(out).rstrip(" ，,；;：:、-—") + suffix


def contains_keyword(text: str | None, keyword: str) -> bool:
    return bool(keyword) and keyword.casefold() in (text or "").casefold()


def count_keyword(text: str | None, keyword: str) -> int:
    if not keyword:
        return 0
    haystack = (text or "").casefold()
    needle = keyword.casefold()
    count = 0
    start = 0
    while True:
        found = haystack.find(needle, start)
        if found < 0:
            break
        count += 1
        start = found + max(1, len(needle))
    return count


def percent(part: int | float, whole: int | float) -> float:
    if not whole:
        return 0.0
    return round(100.0 * part / whole, 1)
