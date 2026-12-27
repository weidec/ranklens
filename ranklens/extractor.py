"""Stdlib HTMLParser extraction for RankLens.

The extractor is intentionally tolerant of real-world markup.  It produces
observable facts only; interpretation and scoring live in ``audit.py``.
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser

from .textutil import normalize_space, word_units

HIDDEN_TAGS = {"script", "style", "noscript", "template", "svg", "canvas"}
BLOCK_TAGS = {
    "p",
    "li",
    "blockquote",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "pre",
    "figcaption",
    "dt",
    "dd",
    "td",
    "th",
}
HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
SEMANTIC_TAGS = {"main", "article", "section", "nav", "header", "footer", "aside"}


def _clean_type(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return []


def _strip_jsonld_wrappers(raw: str) -> str:
    text = raw.strip()
    if text.startswith("<!--"):
        text = text[4:]
    if text.endswith("-->"):
        text = text[:-3]
    text = text.strip()
    if text.startswith("//<![CDATA["):
        text = text[len("//<![CDATA[") :]
    if text.endswith("//]]>"):
        text = text[: -len("//]]>")]
    return text.strip()


def _decode_jsonld(raw: str) -> tuple[list[object], str | None]:
    """Decode one JSON-LD script, tolerating concatenated JSON values."""

    text = _strip_jsonld_wrappers(raw)
    if not text:
        return [], "JSON-LD 内容为空"
    decoder = json.JSONDecoder()
    values: list[object] = []
    index = 0
    try:
        while index < len(text):
            while index < len(text) and text[index].isspace():
                index += 1
            if index >= len(text):
                break
            value, end = decoder.raw_decode(text, index)
            values.append(value)
            index = end
    except (json.JSONDecodeError, ValueError) as exc:
        return [], f"JSON-LD 解析失败：{exc.msg if hasattr(exc, 'msg') else exc}"
    return values, None


class PageExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lang = ""
        self._lang_seen = False
        self.metas: list[dict] = []
        self.meta_by_name: dict[str, str] = {}
        self.meta_by_property: dict[str, str] = {}
        self.link_tags: list[dict] = []
        self.base_href = ""
        self.title = ""
        self.title_count = 0
        self._title_parts: list[str] | None = None
        self._title_seen = False
        self.headings: list[dict] = []
        self._heading_stack: list[dict] = []
        self.anchors: list[dict] = []
        self._active_anchors: list[dict] = []
        self.images: list[dict] = []
        self.times: list[dict] = []
        self._time_stack: list[dict] = []
        self.semantic_counts: dict[str, int] = {tag: 0 for tag in sorted(SEMANTIC_TAGS)}
        self._hidden_depth = 0
        self._in_jsonld = False
        self._jsonld_parts: list[str] = []
        self.jsonld_raw_blocks: list[str] = []
        self.jsonld_values: list[object] = []
        self.jsonld_errors: list[str] = []
        self._document_scope: dict = {"tag": "document", "parts": [], "blocks": []}
        self._scopes: list[dict] = [self._document_scope]
        self._active_scopes: list[dict] = [self._document_scope]
        self._block_stack: list[dict] = []

    # -- parser callbacks -------------------------------------------------
    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs = {str(k).lower(): ("" if v is None else v) for k, v in attrs_list}
        if tag == "html" and not self._lang_seen:
            self._lang_seen = True
            self.lang = attrs.get("lang", "").strip()
        if tag == "base" and not self.base_href:
            href = attrs.get("href", "").strip()
            if href:
                self.base_href = href
        if tag == "meta":
            self._handle_meta(attrs)
        elif tag == "link":
            rel = " ".join(attrs.get("rel", "").lower().split())
            href = attrs.get("href", "").strip()
            if rel or href:
                self.link_tags.append(
                    {
                        "rel": rel,
                        "href": href,
                        "hreflang": attrs.get("hreflang", "").strip(),
                    }
                )
        if tag == "title" and not self._title_seen and self._hidden_depth == 0:
            self._title_parts = []
        if tag in HEADING_TAGS and self._hidden_depth == 0:
            entry = {"tag": tag, "level": int(tag[1]), "parts": []}
            self._heading_stack.append(entry)
        if tag == "a" and self._hidden_depth == 0:
            anchor = {
                "href": attrs.get("href", "").strip(),
                "rel": " ".join(attrs.get("rel", "").lower().split()),
                "label_alt": (attrs.get("aria-label") or attrs.get("title") or "").strip(),
                "content": len(self._active_scopes) > 1,
                "parts": [],
            }
            self.anchors.append(anchor)
            self._active_anchors.append(anchor)
        elif tag == "img" and self._hidden_depth == 0:
            alt = attrs.get("alt") if "alt" in attrs else None
            self.images.append(
                {
                    "src": (attrs.get("src") or attrs.get("data-src") or "").strip(),
                    "alt": alt,
                }
            )
        if tag == "time" and self._hidden_depth == 0:
            self._time_stack.append({"datetime": attrs.get("datetime", "").strip(), "parts": []})
        if tag in SEMANTIC_TAGS:
            self.semantic_counts[tag] = self.semantic_counts.get(tag, 0) + 1
        if tag in HIDDEN_TAGS:
            self._hidden_depth += 1
        if tag == "script":
            script_type = attrs.get("type", "").split(";", 1)[0].strip().lower()
            if script_type == "application/ld+json":
                self._in_jsonld = True
                self._jsonld_parts = []
        if self._hidden_depth > 0:
            return
        if tag in {"article", "main"}:
            scope = {"tag": tag, "parts": [], "blocks": []}
            self._scopes.append(scope)
            self._active_scopes.append(scope)
        if tag in BLOCK_TAGS:
            # Keep words from adjacent blocks from being glued together in
            # main_text (important for keyword boundaries and Latin words).
            for scope in self._active_scopes:
                scope["parts"].append(" ")
            self._block_stack.append({"tag": tag, "parts": [], "had_child": False})
        elif tag == "br":
            for scope in self._active_scopes:
                scope["parts"].append(" ")
            for entry in self._heading_stack:
                entry["parts"].append(" ")
            for anchor in self._active_anchors:
                anchor["parts"].append(" ")
            for entry in self._block_stack:
                entry["parts"].append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        self.handle_starttag(tag, attrs)
        if lowered in {"script", "style", "title", "noscript", "template", "svg", "canvas"}:
            self.handle_endtag(tag)
        elif lowered not in {"meta", "link", "base", "img", "br", "hr", "input", "source", "track", "wbr", "area", "col", "embed", "param"}:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title" and self._title_parts is not None and self._hidden_depth == 0:
            text = normalize_space("".join(self._title_parts))
            self._title_parts = None
            self._title_seen = True
            self.title_count += 1
            if text and not self.title:
                self.title = text
        if tag in HEADING_TAGS and self._heading_stack:
            for index in range(len(self._heading_stack) - 1, -1, -1):
                if self._heading_stack[index]["tag"] == tag:
                    entry = self._heading_stack.pop(index)
                    text = normalize_space("".join(entry["parts"]))
                    if text:
                        self.headings.append(
                            {"level": entry["level"], "tag": tag, "text": text}
                        )
                    break
        if tag == "a" and self._active_anchors and self._hidden_depth == 0:
            anchor = self._active_anchors.pop()
            anchor["text"] = normalize_space("".join(anchor.pop("parts")))
        if tag == "time" and self._time_stack and self._hidden_depth == 0:
            entry = self._time_stack.pop()
            self.times.append(
                {
                    "datetime": entry["datetime"],
                    "text": normalize_space("".join(entry["parts"])),
                }
            )
        if tag == "script" and self._in_jsonld:
            raw = "".join(self._jsonld_parts)
            self._in_jsonld = False
            self._jsonld_parts = []
            self.jsonld_raw_blocks.append(raw)
            values, error = _decode_jsonld(raw)
            if error:
                self.jsonld_errors.append(error)
            else:
                self.jsonld_values.extend(values)
        if tag in HIDDEN_TAGS:
            self._hidden_depth = max(0, self._hidden_depth - 1)
        if tag in BLOCK_TAGS and self._block_stack:
            close_index = None
            for index in range(len(self._block_stack) - 1, -1, -1):
                if self._block_stack[index]["tag"] == tag:
                    close_index = index
                    break
            if close_index is not None:
                entries = self._block_stack[close_index:]
                del self._block_stack[close_index:]
                for entry in reversed(entries):
                    if close_index > 0:
                        self._block_stack[close_index - 1]["had_child"] = True
                    if entry["had_child"]:
                        continue
                    text = normalize_space("".join(entry["parts"]))
                    if text:
                        for scope in self._active_scopes:
                            scope["blocks"].append({"tag": tag, "text": text})
        if tag in {"article", "main"}:
            for index in range(len(self._active_scopes) - 1, 0, -1):
                if self._active_scopes[index]["tag"] == tag:
                    self._active_scopes.pop(index)
                    break

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._jsonld_parts.append(data)
        if self._title_parts is not None and self._hidden_depth == 0:
            self._title_parts.append(data)
        if self._hidden_depth > 0:
            return
        for scope in self._active_scopes:
            scope["parts"].append(data)
        for entry in self._heading_stack:
            entry["parts"].append(data)
        for anchor in self._active_anchors:
            anchor["parts"].append(data)
        for entry in self._time_stack:
            entry["parts"].append(data)
        for entry in self._block_stack:
            entry["parts"].append(data)

    def _handle_meta(self, attrs: dict[str, str]) -> None:
        name = attrs.get("name", "").strip().lower()
        prop = attrs.get("property", "").strip().lower()
        content = attrs.get("content", "").strip()
        record = {"name": name, "property": prop, "content": content}
        self.metas.append(record)
        if name and name not in self.meta_by_name:
            self.meta_by_name[name] = content
        if prop and prop not in self.meta_by_property:
            self.meta_by_property[prop] = content

    # -- finalisation -----------------------------------------------------
    def _choose_scope(self) -> dict:
        articles = [s for s in self._scopes if s["tag"] == "article" and s["parts"]]
        if articles:
            return max(articles, key=lambda s: len("".join(s["parts"])))
        mains = [s for s in self._scopes if s["tag"] == "main" and s["parts"]]
        if mains:
            return max(mains, key=lambda s: len("".join(s["parts"])))
        return self._document_scope

    def _collect_jsonld(self) -> tuple[list[dict], list[str]]:
        top_values: list[dict] = []

        def collect_top(value: object) -> None:
            if isinstance(value, list):
                for item in value:
                    collect_top(item)
            elif isinstance(value, dict):
                if "@graph" in value and isinstance(value["@graph"], list):
                    for item in value["@graph"]:
                        collect_top(item)
                else:
                    top_values.append(value)

        for value in self.jsonld_values:
            collect_top(value)
        types: list[str] = []
        for node in top_values:
            for value_type in _clean_type(node.get("@type")):
                if value_type not in types:
                    types.append(value_type)
        return top_values, types

    def extract(self) -> dict:
        # Close any unterminated blocks/headings so malformed HTML still yields
        # deterministic facts instead of silently dropping visible text.
        for entry in reversed(self._block_stack):
            text = normalize_space("".join(entry["parts"]))
            if text and not entry["had_child"]:
                for scope in self._active_scopes:
                    scope["blocks"].append({"tag": entry["tag"], "text": text})
        self._block_stack = []
        for entry in self._heading_stack:
            text = normalize_space("".join(entry["parts"]))
            if text:
                self.headings.append(
                    {"level": entry["level"], "tag": entry["tag"], "text": text}
                )
        self._heading_stack = []
        for anchor in self._active_anchors:
            anchor["text"] = normalize_space("".join(anchor.pop("parts", [])))
        self._active_anchors = []
        for anchor in self.anchors:
            if not anchor.get("text"):
                anchor["text"] = anchor.get("label_alt", "")
            anchor.pop("label_alt", None)
            anchor.pop("parts", None)

        chosen = self._choose_scope()
        main_text = normalize_space("".join(chosen["parts"]))
        blocks: list[dict] = []
        seen_consecutive = None
        for block in chosen["blocks"]:
            text = normalize_space(block["text"])
            if not text or text == seen_consecutive:
                continue
            blocks.append({"tag": block["tag"], "text": text})
            seen_consecutive = text

        jsonld_top, jsonld_types = self._collect_jsonld()
        return {
            "lang": self.lang,
            "title": self.title,
            "title_count": self.title_count,
            "base_href": self.base_href,
            "metas": self.metas,
            "meta_by_name": self.meta_by_name,
            "meta_by_property": self.meta_by_property,
            "link_tags": self.link_tags,
            "headings": self.headings,
            "anchors": self.anchors,
            "images": self.images,
            "times": self.times,
            "semantic_counts": self.semantic_counts,
            "main_text": main_text,
            "blocks": blocks,
            "main_scope": chosen["tag"],
            "word_count": word_units(main_text),
            "jsonld_raw_count": len(self.jsonld_raw_blocks),
            "jsonld_errors": self.jsonld_errors,
            "jsonld_types": jsonld_types,
            "jsonld_nodes": jsonld_top,
        }


def extract_page(html: str) -> dict:
    parser = PageExtractor()
    parser.feed(html or "")
    parser.close()
    return parser.extract()
