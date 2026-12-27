"""Deterministic content brief and suggested-copy generator.

No network calls, no API keys and no fabricated page facts.  Suggested copy is
derived only from the user's keywords, observed page elements and explicitly
marked placeholders.  Anything that is not page copy is labelled as a
suggestion/template.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from urllib.parse import urljoin, urlsplit

from .audit import _is_question_heading
from .textutil import (
    contains_keyword,
    display_width,
    normalize_space,
    snippet,
    truncate_display,
)

_FAQ_HEADING_RE = re.compile(r"(?:常见问题|FAQ|Q\s*&\s*A|问答)", re.IGNORECASE)
_QUICK_HEADING_RE = re.compile(
    r"(?:快速回答|核心结论|一句话结论|直接回答|TL;DR|quick answer)", re.IGNORECASE
)
_GENERIC_ANCHORS = {
    "点击这里",
    "这里",
    "了解更多",
    "阅读更多",
    "详情",
    "查看详情",
    "更多",
    "click here",
    "here",
    "learn more",
    "read more",
    "more",
}


def _contains(text: str | None, keyword: str) -> bool:
    return contains_keyword(text, keyword)


def _strip_brand(title: str, brand: str) -> str:
    if not title:
        return ""
    if brand:
        pattern = re.compile(r"\s*[|｜\-–—_·]\s*" + re.escape(brand) + r"\s*$", re.IGNORECASE)
        cleaned = pattern.sub("", title).strip()
        if cleaned:
            return cleaned
    parts = re.split(r"\s+[|｜]\s+|\s+[–—]\s+|\s+-\s+", title, maxsplit=1)
    return parts[0].strip() if parts and parts[0].strip() else title


def _valid_iso(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?$", value):
        return value.replace(" ", "T", 1)
    return None


def _absolute_url(value: str | None, base: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    if re.match(r"^https?://", value, re.I):
        return value
    if base:
        joined = urljoin(base, value)
        if re.match(r"^https?://", joined, re.I):
            return joined
    return None


def _infer_focus_keyword(title: str, h1s: list[str], brand: str) -> str:
    source = normalize_space(h1s[0] if h1s else _strip_brand(title, brand))
    if not source:
        return "页面主题"
    parts = re.split(r"[：:｜|？?！!。]", source, maxsplit=1)
    if parts and parts[0].strip():
        source = parts[0].strip()
    source = source.strip("《》「」“”\"' ")
    return truncate_display(source, 32, suffix="") or "页面主题"


def _title_options(title: str, h1s: list[str], keyword: str, brand: str) -> tuple[list[dict], str]:
    bases: list[tuple[str, str, str]] = []
    seen_bases: set[str] = set()

    def add_base(text: str, kind: str, rationale: str) -> None:
        clean = normalize_space(text)
        if not clean or clean.casefold() in seen_bases:
            return
        seen_bases.add(clean.casefold())
        bases.append((clean, kind, rationale))

    if title:
        add_base(title, "current", "保留现有标题作为基础")
    if h1s:
        if normalize_space(h1s[0]).casefold() != normalize_space(title).casefold():
            add_base(h1s[0], "h1", "以现有 H1 为主干，统一标题与正文主题")
        if keyword and not _contains(h1s[0], keyword):
            add_base(f"{keyword}：{h1s[0]}", "keyword_h1", "在现有 H1 前补充主关键词")
    if not h1s and keyword:
        if title and not _contains(title, keyword):
            add_base(f"{keyword}：{_strip_brand(title, brand)}", "keyword_title", "在精简后的现有标题前补充主关键词")
        elif not title:
            add_base(keyword, "keyword_only", "页面尚无标题，先以主关键词作为最小可用标题")

    candidates: list[dict] = []
    seen: set[str] = set()
    for base, kind, rationale in bases:
        variants = [(base, rationale)]
        if brand and brand.casefold() not in base.casefold():
            with_brand = f"{base}｜{brand}"
            if display_width(with_brand) <= 84:
                variants.append((with_brand, rationale + f"，并追加品牌名「{brand}」"))
        for text, why in variants:
            key = text.casefold()
            if key in seen:
                continue
            seen.add(key)
            width = display_width(text)
            kw_ok = bool(keyword) and _contains(text, keyword)
            if kind == "current" and (not keyword or kw_ok) and 24 <= width <= 64:
                why = "保留原标题：已包含主关键词且显示宽度合规"
            elif kind == "current" and (not keyword or kw_ok):
                why = "保留原标题作为基础，但显示宽度需要再调整" if not 24 <= width <= 64 else why
            candidates.append(
                {
                    "text": text,
                    "display_width": width,
                    "chars": len(text),
                    "has_keyword": kw_ok,
                    "based_on": kind,
                    "preserves_current": kind == "current" and bool(title) and text == normalize_space(title),
                    "rationale": why,
                }
            )

    def score(candidate: dict, index: int) -> float:
        width = candidate["display_width"]
        value = 0.0
        if candidate["has_keyword"]:
            value += 100
        if candidate.get("preserves_current") and candidate["has_keyword"] and 24 <= width <= 64:
            # If the existing title already meets the transparent targets, keep
            # it as the recommended option instead of churning it for churn's sake.
            value += 1000
        if 24 <= width <= 64:
            value += 70
        elif 12 <= width <= 84:
            value += 15
        value -= abs(width - 44) * 0.25
        value -= index * 0.01
        return value

    ranked = [
        (score(candidate, index), index, candidate)
        for index, candidate in enumerate(candidates)
    ]
    ranked.sort(key=lambda row: (-row[0], row[1]))
    selected = ranked[0][2] if ranked else None
    options: list[dict] = []
    if selected is not None:
        options.append({**selected, "recommended": True})
        for _score, _index, candidate in ranked[1:]:
            if len(options) >= 3:
                break
            options.append({**candidate, "recommended": False})
        suggested = selected["text"]
        rationale = selected["rationale"]
    else:
        suggested = keyword or "页面主题"
        rationale = "页面信息不足，以主关键词作为临时标题占位。"
    return options, suggested if not options else f"{suggested}\n{rationale}"


def _choose_title(title: str, h1s: list[str], keyword: str, brand: str) -> tuple[str, list[dict], str]:
    options, combined = _title_options(title, h1s, keyword, brand)
    if not options:
        return combined, [], "页面信息不足，以主关键词作为临时标题占位。"
    suggested, rationale = combined.split("\n", 1)
    return suggested, options, rationale


def _clean_topic(text: str) -> str:
    clean = normalize_space(text).rstrip("？?。.!！：:")
    # Prefer the meaningful clause after a colon: "选题地图：围绕一个核心问题"
    # reads better inside a description as "围绕一个核心问题".
    if "：" in clean:
        tail = clean.split("：", 1)[1].strip()
        if tail:
            clean = tail
    return clean.rstrip("？?。.!！：:")


def _meta_candidates(
    meta_description: str,
    title: str,
    h1s: list[str],
    h2s: list[str],
    keyword: str,
    brand: str,
) -> list[dict]:
    records: list[dict] = []

    def add(text: str, kind: str, rationale: str) -> None:
        clean = normalize_space(text)
        if not clean or any(r["text"].casefold() == clean.casefold() for r in records):
            return
        width = display_width(clean)
        records.append(
            {
                "text": clean,
                "display_width": width,
                "has_keyword": _contains(clean, keyword),
                "kind": kind,
                "rationale": rationale,
                "preserves_current": kind == "current"
                and bool(meta_description)
                and clean == normalize_space(meta_description),
            }
        )

    if meta_description:
        add(
            meta_description,
            "current",
            "保留现有摘要作为基础"
            if not (120 <= display_width(meta_description) <= 320 and _contains(meta_description, keyword))
            else "保留现有摘要：已包含主关键词且显示宽度合规",
        )
    unique_topics: list[str] = []
    for heading in h2s:
        topic = _clean_topic(heading)
        if topic and topic.casefold() not in {t.casefold() for t in unique_topics}:
            unique_topics.append(topic)
    unique_topics = unique_topics[:3]
    lead_variants = [f"{keyword}怎么做？", f"想系统做好{keyword}？", f"{keyword}全解析：", f"{keyword}："]
    generated: list[str] = []
    if unique_topics:
        # Try three, two and one topic so a long H2 never forces awkward
        # ellipsis or pushes the suggested description out of the width guide.
        topic_sets: list[list[str]] = []
        for count in (3, 2, 1):
            subset = unique_topics[:count]
            if subset and subset not in topic_sets:
                topic_sets.append(subset)
        for topics in topic_sets:
            topic_text = "、".join(topics)
            ending_variants = [
                f"围绕{topic_text}展开，系统梳理关键方法、执行步骤、常见问题与复盘要点，帮助你建立清晰的行动路径，把{keyword}真正落到日常工作中。",
                f"从{topic_text}入手，给出可执行的方法、检查清单、常见问题解答与复盘思路，帮助你把{keyword}做成可持续的内容资产。",
                f"围绕{topic_text}展开，梳理关键方法、执行要点与常见问题，帮助你建立清晰的行动路径。",
            ]
            if len(topics) == 3:
                ending_variants.append(
                    f"从{topic_text}三个角度展开，给出可执行的方法、检查清单与常见问题解答。"
                )
            for lead in lead_variants:
                for ending in ending_variants:
                    generated.append(lead + ending)
            # Compact variants keep the description inside the width guide when
            # the keyword itself is long.
            generated.extend(ending_variants)
    else:
        base = normalize_space(title or (h1s[0] if h1s else ""))
        base = _strip_brand(base, brand) if base else ""
        core = (
            f"本文围绕{base}，系统梳理核心方法、执行步骤、常见问题与复盘要点，帮助你建立清晰的行动路径。"
            if base
            else "本文系统梳理核心方法、执行步骤、常见问题与复盘要点，帮助你建立清晰的行动路径。"
        )
        for lead in lead_variants:
            generated.append(lead + core)
        generated.append(core)
    for text in generated:
        add(text, "generated", "由主关键词、现有 H2 主题与建议结构确定性组合，不含未经验证的数据")
    if brand and records:
        first_generated = next((r for r in records if r["kind"] == "generated"), None)
        if first_generated and brand.casefold() not in first_generated["text"].casefold():
            with_brand = f"{first_generated['text']}｜{brand}"
            if display_width(with_brand) <= 330:
                add(with_brand, "generated_brand", "生成文案并追加品牌名")
    return records


def _choose_meta(
    meta_description: str,
    title: str,
    h1s: list[str],
    h2s: list[str],
    keyword: str,
    brand: str,
) -> tuple[list[dict], str]:
    records = _meta_candidates(meta_description, title, h1s, h2s, keyword, brand)

    def score(record: dict, index: int) -> float:
        width = record["display_width"]
        value = 0.0
        if 120 <= width <= 320:
            value += 100
        elif 70 <= width <= 360:
            value += 20
        if record["has_keyword"]:
            value += 45
        if record.get("preserves_current") and record["has_keyword"] and 120 <= width <= 320:
            value += 1000
        value -= abs(width - 220) * 0.08
        value -= index * 0.01
        return value

    ranked = sorted(
        [(score(record, index), index, record) for index, record in enumerate(records)],
        key=lambda row: (-row[0], row[1]),
    )
    ordered = [row[2] for row in ranked]
    return ordered, ordered[0]["text"] if ordered else keyword


def _choose_h1(h1s: list[str], title: str, keyword: str, brand: str) -> tuple[str, str]:
    unique_h1s: list[str] = []
    for item in h1s:
        clean = normalize_space(item)
        if clean and clean.casefold() not in {x.casefold() for x in unique_h1s}:
            unique_h1s.append(clean)
    if len(unique_h1s) == 1 and _contains(unique_h1s[0], keyword):
        return unique_h1s[0], "保留现有 H1：唯一且命中主关键词"
    if unique_h1s:
        chosen = next((x for x in unique_h1s if _contains(x, keyword)), unique_h1s[0])
        if _contains(chosen, keyword):
            why = "保留命中主关键词的现有 H1，并把其余 H1 改为 H2" if len(h1s) > 1 else "保留现有 H1（与主关键词一致）"
            return chosen, why
        why = "现有 H1 未包含主关键词，建议在 H1 中自然加入" if len(unique_h1s) == 1 else "页面存在多个 H1，建议只保留一条并自然加入主关键词"
        return f"{keyword}：{chosen}", why
    base = normalize_space(title) or keyword
    base = _strip_brand(base, brand) or keyword
    if not _contains(base, keyword):
        base = f"{keyword}：{base}"
    return base, "页面缺少 H1，建议以现有标题或主关键词为基础新建唯一 H1"


def _faq_and_outline(
    facts: dict,
    keyword: str,
    keywords: list[str],
    status: dict[str, str],
) -> tuple[list[dict], list[dict]]:
    headings = facts["page"]["headings"]
    existing_outline = [
        {"level": h["level"], "text": h["text"], "source": "existing", "note": ""}
        for h in headings
        if h["level"] in {2, 3}
    ]
    existing_questions: list[str] = []
    for h in headings:
        if 2 <= h["level"] <= 4 and _is_question_heading(h["text"]):
            if h["text"].casefold() not in {q.casefold() for q in existing_questions}:
                existing_questions.append(h["text"])
    existing_questions = existing_questions[:8]

    faq: list[dict] = [
        {
            "question": q,
            "source": "existing",
            "answer_hint": "保留问题；在标题后补 40–120 字直接回答，再补充依据、例子或来源。",
        }
        for q in existing_questions
    ]
    supplement_pool: list[str] = []
    for secondary in keywords[1:3]:
        supplement_pool.append(f"{secondary}应该如何落地？")
    supplement_pool.extend(
        [
            f"{keyword}适合哪些团队或业务场景？",
            f"如何衡量{keyword}的效果？",
            f"做{keyword}常见的误区有哪些？",
            f"{keyword}多久能看到效果？",
        ]
    )
    seen_questions = {q.casefold() for q in existing_questions}
    generated_questions: list[str] = []
    for question in supplement_pool:
        if question.casefold() in seen_questions:
            continue
        seen_questions.add(question.casefold())
        generated_questions.append(question)
    target_faq = 4
    needed = max(0, target_faq - len(faq))
    for question in generated_questions[:needed]:
        faq.append(
            {
                "question": question,
                "source": "suggested",
                "answer_hint": "用 2–4 句直接回答，给出具体做法或判断标准，并标注可核验来源；不得编造数据。",
            }
        )
    supplemental_questions = [item["question"] for item in faq if item["source"] == "suggested"]

    outline: list[dict] = [dict(item) for item in existing_outline]
    has_quick_heading = any(_QUICK_HEADING_RE.search(item["text"]) for item in outline)
    if not has_quick_heading and status.get("answer_first") != "pass":
        outline.insert(
            0,
            {
                "level": 2,
                "text": "快速回答",
                "source": "suggested",
                "note": "放在 H1 后、首个 H2 前，用约 80–200 字先给结论，再给 1–2 条依据；标题也可改成具体问句。",
            },
        )

    faq_index = next(
        (
            index
            for index, item in enumerate(outline)
            if item["level"] == 2 and _FAQ_HEADING_RE.search(item["text"])
        ),
        None,
    )

    # Add a few concrete H2 sections only where coverage is thin.
    section_pool: list[str] = []
    for secondary in keywords[1:4]:
        section_pool.append(f"{secondary}：关键做法与常见问题")
    section_pool.extend(
        [
            f"{keyword}的核心方法与框架",
            f"{keyword}执行步骤与检查清单",
            f"{keyword}的常见误区与边界条件",
        ]
    )
    seen_sections = {item["text"].casefold() for item in outline}
    h2_count = sum(1 for item in outline if item["level"] == 2)
    for section in section_pool:
        if h2_count >= 3:
            break
        if section.casefold() in seen_sections:
            continue
        new_item = {
            "level": 2,
            "text": section,
            "source": "suggested",
            "note": "建议新增：围绕该小节补充页面当前缺少的具体方法、步骤或例子。",
        }
        if faq_index is not None:
            # Keep the FAQ section last by inserting new sections before it.
            while faq_index > 0 and outline[faq_index - 1]["level"] == 3:
                faq_index -= 1
            outline.insert(faq_index, new_item)
            faq_index += 1
        else:
            outline.append(new_item)
        seen_sections.add(section.casefold())
        h2_count += 1

    should_add_faq_section = faq_index is None and bool(supplemental_questions)
    if should_add_faq_section:
        faq_index = len(outline)
        outline.append(
            {
                "level": 2,
                "text": "常见问题（FAQ）",
                "source": "suggested",
                "note": "只保留读者真正会问的问题；每个问题后紧跟 2–4 句回答，不要只堆问题。",
            }
        )
    if faq_index is not None and supplemental_questions:
        insert_at = faq_index + 1
        while insert_at < len(outline) and outline[insert_at]["level"] == 3:
            insert_at += 1
        new_h3 = [
            {
                "level": 3,
                "text": question,
                "source": "suggested",
                "note": "建议新增问题：补上直接回答，并优先引用真实案例或数据。",
            }
            for question in supplemental_questions
            if question.casefold() not in {item["text"].casefold() for item in outline}
        ]
        outline[insert_at:insert_at] = new_h3
    return outline, faq


def _outline_markdown(outline: list[dict]) -> str:
    lines: list[str] = []
    for item in outline:
        indent = "  " * max(0, item["level"] - 2)
        suffix = "（建议补充）" if item["source"] == "suggested" else ""
        lines.append(f"{indent}- H{item['level']}｜{item['text']}{suffix}")
    return "\n".join(lines)


def _choose_schema(facts: dict, keywords: list[str], faq: list[dict], keyword: str) -> dict:
    existing = list(facts["structured_data"]["types"])
    existing_lower = {t.casefold() for t in existing}
    h1s = facts["page"]["h1s"]
    h2s = [h["text"] for h in facts["page"]["headings"] if h["level"] == 2]
    corpus = " ".join([facts["page"]["title"], *h1s, *h2s, *keywords]).casefold()
    product_intent = any(term in corpus for term in ("价格", "套餐", "购买", "立即购买", "免费试用", "定价", "pricing", "buy now", "add to cart"))
    howto_intent = any(term in corpus for term in ("如何", "怎么", "教程", "步骤", "指南", "how to", "tutorial", "guide"))
    existing_primary = next(
        (
            t
            for t in ("Article", "BlogPosting", "NewsArticle", "Product", "HowTo", "FAQPage")
            if t.casefold() in existing_lower
        ),
        None,
    )
    if existing_primary:
        primary = existing_primary
    elif product_intent:
        primary = "Product"
    elif howto_intent:
        primary = "HowTo"
    else:
        primary = "Article"
    supporting: list[str] = []
    if primary != "FAQPage" and len(faq) >= 2 and "faqpage" not in existing_lower:
        supporting.append("FAQPage")
    if "breadcrumblist" not in existing_lower:
        supporting.append("BreadcrumbList")
    if primary == "FAQPage" and "article" not in existing_lower:
        supporting.append("Article")

    if primary.casefold() in existing_lower:
        status = "present" if not supporting else "partial"
        rationale = f"页面已检测到 {primary}，建议保留并确保与可见内容一致。"
        if supporting:
            rationale += "可补充：" + "、".join(supporting) + "。"
    else:
        status = "missing"
        rationale = f"页面当前未发现 {primary} 类型；结合现有内容与关键词，建议优先补充 {primary}。"
        if supporting:
            rationale += "可配合：" + "、".join(supporting) + "。"
    if "FAQPage" in supporting:
        rationale += " 添加 FAQPage 前，必须先在页面发布对应的可见问答。"
    return {"primary": primary, "supporting": supporting, "status": status, "rationale": rationale}


def _schema_jsonld(
    schema_type: str,
    facts: dict,
    keyword: str,
    suggested_h1: str,
    suggested_meta: str,
    faq: list[dict],
    base_url: str | None,
) -> str:
    page = facts["page"]
    eeat = facts["eeat"]
    data: dict = {"@context": "https://schema.org", "@type": schema_type}
    if schema_type in {"Article", "BlogPosting", "NewsArticle"}:
        data["headline"] = suggested_h1 or page["title"] or keyword
        data["description"] = suggested_meta
        if page.get("html_lang"):
            data["inLanguage"] = page["html_lang"]
        canonical = page.get("canonical")
        url = canonical if re.match(r"^https?://", canonical or "", re.I) else base_url
        if url:
            data["mainEntityOfPage"] = {"@type": "WebPage", "@id": url}
        if facts["eeat"].get("author_name"):
            data["author"] = {"@type": "Person", "name": facts["eeat"]["author_name"]}
        published = _valid_iso(eeat.get("observed_published"))
        modified = _valid_iso(eeat.get("observed_modified"))
        if published:
            data["datePublished"] = published
        if modified:
            data["dateModified"] = modified
        og_image = facts["social"]["og"].get("og:image")
        absolute_image = _absolute_url(og_image, base_url)
        if absolute_image:
            data["image"] = absolute_image
    elif schema_type == "FAQPage":
        data["mainEntity"] = [
            {
                "@type": "Question",
                "name": item["question"],
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": "【请按页面事实填写 2–4 句直接回答】",
                },
            }
            for item in faq[:6]
        ]
    elif schema_type == "HowTo":
        data["name"] = suggested_h1 or keyword
        data["description"] = suggested_meta
        data["step"] = [
            {
                "@type": "HowToStep",
                "name": f"【步骤 {index} 名称】",
                "text": f"【填写步骤 {index} 的具体做法与判断标准】",
            }
            for index in range(1, 4)
        ]
    elif schema_type == "Product":
        data["name"] = page["title"] or suggested_h1 or keyword
        data["description"] = suggested_meta
        data["offers"] = {
            "@type": "Offer",
            "price": "【请填写真实价格】",
            "priceCurrency": "CNY",
            "availability": "https://schema.org/InStock",
        }
    return json.dumps(data, ensure_ascii=False, indent=2)


def _internal_links(facts: dict, keywords: list[str], keyword: str) -> tuple[list[dict], str]:
    ideas: list[dict] = []
    for example in facts["links"]["internal_examples"][:4]:
        text = normalize_space(example.get("text"))
        if not text or text.casefold() in _GENERIC_ANCHORS:
            anchor = f"延伸阅读：{keyword}"
        else:
            anchor = text
        ideas.append(
            {
                "target": text or example["url"],
                "url": example["url"],
                "anchor": anchor,
                "source": "existing",
                "action": "在正文相关段落中添加上下文内链",
                "rationale": "这是当前页面中已出现的站内目标；请确认目标页仍可访问且与所在段落直接相关。",
            }
        )
    proposed_targets: list[str] = []
    for secondary in keywords[1:5]:
        proposed_targets.append(secondary)
    proposed_targets.extend(
        [
            f"{keyword}的核心方法",
            f"{keyword}的执行步骤与检查清单",
            f"{keyword}常见问题",
        ]
    )
    for target in proposed_targets:
        if len(ideas) >= 6:
            break
        if any(target.casefold() == idea["anchor"].casefold() for idea in ideas):
            continue
        ideas.append(
            {
                "target": f"“{target}”主题页",
                "url": None,
                "anchor": f"了解{target}",
                "source": "proposed",
                "action": "确认站内是否已有对应页面；有则从本页链接，无则先列入内容日历新建",
                "rationale": "来自关键词或建议大纲的站内主题建议；当前页面链接与所提供关键词中没有足够证据表明该页已存在。",
            }
        )
    lines = []
    for idea in ideas:
        if idea["url"]:
            lines.append(f"- [已有站内目标] {idea['url']} — 建议锚文本「{idea['anchor']}」；{idea['action']}。")
        else:
            lines.append(f"- [建议确认/新建] {idea['target']} — 建议锚文本「{idea['anchor']}」；{idea['action']}。")
    return ideas, "\n".join(lines)


def _social_snippet(
    suggested_title: str,
    suggested_meta: str,
    page_url: str,
    og_image: str,
    page_url_known: bool,
) -> str:
    title_attr = html_lib.escape(suggested_title, quote=True)
    meta_attr = html_lib.escape(suggested_meta, quote=True)
    url_attr = html_lib.escape(page_url, quote=True)
    image_attr = html_lib.escape(og_image, quote=True)
    return "\n".join(
        [
            f'<meta property="og:title" content="{title_attr}">',
            f'<meta property="og:description" content="{meta_attr}">',
            '<meta property="og:type" content="article">',
            f'<meta property="og:url" content="{url_attr}">',
            f'<meta property="og:image" content="{image_attr}">',
            '<meta name="twitter:card" content="summary_large_image">',
            f'<meta name="twitter:title" content="{title_attr}">',
            f'<meta name="twitter:description" content="{meta_attr}">',
            f'<meta name="twitter:image" content="{image_attr}">',
        ]
    )


def _clean_quick_answer_template(keyword: str) -> str:
    return (
        f"快速回答：{keyword}的核心是【用一句话写出你的核心结论】。"
        f"它主要帮助【目标读者】解决【具体问题】，关键做法包括：①【要点一】；②【要点二】；③【要点三】。\n\n"
        "依据：【补充 1–2 个真实数据、案例或来源；没有可靠来源就删去本行，不要编造】。"
    )


def generate_brief(
    facts: dict,
    checks: list[dict],
    issues: list[dict],
    keywords: list[str],
    source: dict | None = None,
) -> dict:
    """Build the brief, attach ``suggested_copy`` to issues and return the brief."""

    source = source or {}
    page = facts["page"]
    status = {check["id"]: check["status"] for check in checks}
    user_keywords = [normalize_space(k) for k in keywords if normalize_space(k)]
    title = page["title"]
    h1s = page["h1s"]
    h2s = [h["text"] for h in page["headings"] if h["level"] == 2]
    brand = normalize_space(facts["social"].get("site_name"))
    base_url = facts["links"].get("base_url")
    if not brand and base_url:
        host = urlsplit(base_url).hostname or ""
        brand = host.removeprefix("www.")
    if user_keywords:
        keyword = user_keywords[0]
        keyword_source = "user"
    else:
        keyword = _infer_focus_keyword(title, h1s, brand)
        keyword_source = "inferred"

    suggested_title, title_options, title_rationale = _choose_title(title, h1s, keyword, brand)
    meta_options, suggested_meta = _choose_meta(
        page["meta_description"], title, h1s, h2s, keyword, brand
    )
    chosen_meta = next((r for r in meta_options if r["text"] == suggested_meta), None)
    meta_width = display_width(suggested_meta)
    suggested_h1, h1_rationale = _choose_h1(h1s, title, keyword, brand)
    outline, faq = _faq_and_outline(facts, keyword, user_keywords, status)
    outline_md = _outline_markdown(outline)
    faq_md = "\n".join(f"- {item['question']}" for item in faq)
    schema = _choose_schema(facts, user_keywords, faq, keyword)
    schema_jsonld = _schema_jsonld(
        schema["primary"], facts, keyword, suggested_h1, suggested_meta, faq, base_url
    )
    internal_links, internal_links_md = _internal_links(facts, user_keywords, keyword)

    quick = facts["geo"]["quick_answer"]
    if quick.get("found"):
        quick_answer_text = quick["text"]
        quick_answer_source = "existing"
        quick_answer_label = quick.get("label", "页面开头已存在直接回答块")
    else:
        quick_answer_text = _clean_quick_answer_template(keyword)
        quick_answer_source = "template"
        quick_answer_label = "建议模板：请用真实结论、事实与来源替换方括号内容"

    page_url = base_url or "https://your-domain.example/this-page"
    page_url_known = bool(base_url)
    canonical_value = base_url or "https://your-domain.example/this-page"
    canonical_snippet = f'<link rel="canonical" href="{html_lib.escape(canonical_value, quote=True)}">'
    canonical_note = (
        "使用此页最终选定的规范 URL；如果当前 URL 含跟踪参数，请改为首选版本。"
        if page_url_known
        else "请把占位 URL 替换为页面的首选规范 URL。"
    )
    existing_og_image = facts["social"]["og"].get("og:image")
    og_image = _absolute_url(existing_og_image, base_url)
    if not og_image:
        og_image = "https://your-domain.example/og-cover.jpg"
    social_snippet = _social_snippet(suggested_title, suggested_meta, page_url, og_image, page_url_known)
    robots_tokens = " ".join(str(v).lower() for v in page["robots_meta"].values())
    robots_snippet = '<meta name="robots" content="index, follow">'
    if "noindex" in robots_tokens or "none" in robots_tokens or "nofollow" in robots_tokens:
        robots_note = "当前 robots 指令会限制索引或链接跟踪；确认页面应参与搜索后，用下面的指令替换现有 meta robots。"
    else:
        robots_note = "页面当前未发现阻断性 robots 指令；如需显式声明，可使用以下写法。"
    viewport_snippet = '<meta name="viewport" content="width=device-width, initial-scale=1">'
    lang_value = page["html_lang"] if page.get("html_lang") else "zh-CN"
    lang_snippet = f'<html lang="{html_lib.escape(lang_value, quote=True)}">'
    lang_note = (
        "沿用现有语言标签，并确保与正文主语言一致。"
        if page.get("html_lang")
        else "示例为 zh-CN；请替换为页面实际主语言（如 en、zh-TW）。"
    )
    author_name = facts["eeat"].get("author_name")
    byline = f"作者：{author_name}｜【职位/相关资历】｜最后更新：YYYY-MM-DD" if author_name else "作者：【真实姓名】｜【职位/相关资历】｜最后更新：YYYY-MM-DD"
    byline_note = "如已有作者信息，请补充真实资历或作者页链接；不要虚构姓名或头衔。"
    date_display_note = (
        "在正文开头或文末显著展示“最后更新：YYYY-MM-DD”，只填写真实日期；"
        "更新时同步修改 JSON-LD dateModified 与可见日期，并保留原始发布日期。"
    )
    trust_labels = [item["label"] for item in facts["eeat"]["trust_links"].values()]
    missing_trust = [
        label
        for tid, label in (("about", "关于/团队"), ("contact", "联系"), ("policy", "隐私/条款/纠错"))
        if tid not in facts["eeat"]["trust_links"]
    ]
    trust_checklist = (
        "在页脚或正文中补齐信任入口："
        + "、".join(missing_trust)
        + "。确保每个入口真实可达并写明发布主体、联系方式与纠错方式。"
        + (f" 当前已识别：{'、'.join(trust_labels)}。" if trust_labels else " 当前未识别到相关链接。")
    )
    image_bad = facts["images"].get("bad_examples") or []
    if image_bad:
        bad_src = image_bad[0]["src"]
        image_alt_example = (
            f"图片 {bad_src} 的 alt 建议按实际画面填写："
            f"「【画面主体】与【{keyword}】的关系或作用」；若是纯装饰图片，改为 alt=\"\"。"
        )
    else:
        image_alt_example = (
            "信息性图片的 alt 按实际画面填写「画面主体 + 语境」；纯装饰图片使用 alt=\"\"。"
        )
    external_domains = facts["links"].get("external_domains") or []
    numeric_count = facts["geo"].get("numeric_mentions", 0)
    evidence_checklist = (
        "为关键数字与结论补上来源链接、数据口径与日期。"
        + (f" 页面已有可核验线索：外链域名 {'、'.join(external_domains[:4])}，数字/量化表达 {numeric_count} 处。" if external_domains or numeric_count else " 页面当前未识别到外链或量化表达，请优先补充真实、可核验的来源。")
        + " 不要编造统计数字、客户案例或引用。"
    )
    schema_snippet_note = (
        "JSON-LD 为参考片段：保留已有并为空的事实字段不写入；方括号占位内容须按页面实际信息填写。"
        if not schema["supporting"]
        else "JSON-LD 仅展示主类型；支持类型见 schema_supporting，添加前须确保页面上有对应可见内容。"
    )

    copy_pack: dict[str, str] = {
        "title_present": suggested_title,
        "title_length": suggested_title,
        "keyword_title": suggested_title,
        "meta_present": suggested_meta,
        "meta_length": suggested_meta,
        "keyword_meta": suggested_meta,
        "single_h1": suggested_h1,
        "keyword_h1": suggested_h1,
        "heading_coverage": outline_md,
        "heading_hierarchy": outline_md,
        "keyword_body": quick_answer_text,
        "content_depth": outline_md,
        "readability": quick_answer_text,
        "scannability": outline_md,
        "link_depth": internal_links_md,
        "descriptive_anchors": internal_links_md,
        "image_alt": image_alt_example,
        "canonical": canonical_snippet,
        "robots_meta": robots_snippet,
        "viewport": viewport_snippet,
        "structured_data": schema_jsonld,
        "social_tags": social_snippet,
        "lang": lang_snippet,
        "author_signal": byline,
        "date_signal": date_display_note,
        "trust_pages": trust_checklist,
        "answer_first": quick_answer_text,
        "qa_structure": faq_md,
        "verifiable_evidence": evidence_checklist,
    }
    for issue in issues:
        issue["suggested_copy"] = copy_pack.get(issue["id"])
        issue["copy_note"] = (
            "建议文案：由页面可见信息与关键词确定性生成，不是页面原文；复制前请核对事实并按实际语气修改。"
            if issue["suggested_copy"]
            else ""
        )

    brief = {
        "focus_keyword": keyword,
        "keyword_source": keyword_source,
        "keyword_list": user_keywords,
        "title_options": title_options,
        "suggested_title": suggested_title,
        "title_width": display_width(suggested_title),
        "title_rationale": title_rationale,
        "suggested_meta_description": suggested_meta,
        "meta_width": meta_width,
        "meta_rationale": chosen_meta["rationale"] if chosen_meta else "",
        "meta_options": meta_options[:4],
        "suggested_h1": suggested_h1,
        "h1_rationale": h1_rationale,
        "outline": outline,
        "outline_markdown": outline_md,
        "faq": faq,
        "faq_markdown": faq_md,
        "schema_type": schema["primary"],
        "schema_supporting": schema["supporting"],
        "schema_status": schema["status"],
        "schema_rationale": schema["rationale"],
        "schema_jsonld": schema_jsonld,
        "schema_note": schema_snippet_note,
        "internal_links": internal_links[:7],
        "internal_links_markdown": internal_links_md,
        "quick_answer": {
            "text": quick_answer_text,
            "source": quick_answer_source,
            "label": quick_answer_label,
        },
        "social_snippet": social_snippet,
        "robots_snippet": robots_snippet,
        "robots_note": robots_note,
        "viewport_snippet": viewport_snippet,
        "lang_snippet": lang_snippet,
        "lang_note": lang_note,
        "canonical_snippet": canonical_snippet,
        "canonical_note": canonical_note,
        "author_byline_template": byline,
        "author_byline_note": byline_note,
        "date_display_note": date_display_note,
        "trust_links_checklist": trust_checklist,
        "image_alt_example": image_alt_example,
        "evidence_checklist": evidence_checklist,
        "prioritized_fixes": [dict(issue) for issue in issues],
        "generation_note": "本地确定性生成，无需 API Key。建议文案不是页面原文；引用数据与事实前必须人工核实。",
    }
    return brief
