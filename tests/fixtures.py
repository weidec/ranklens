from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def demo_html() -> str:
    return (ROOT / "ranklens" / "demo" / "sample-page.html").read_text(encoding="utf-8")


def small_page(
    title: str = "流程审计指南：让内容团队减少返工并提升交付质量",
    description: str = "流程审计指南帮助你找出内容生产中的重复审批、责任不清与标准缺失，并提供可以直接套用的检查清单、复盘方法和 30 天改进计划，让团队协作更清晰。",
    h1: str = "流程审计指南",
    article: str = "<p>这是一段正文。</p>",
    head: str = "",
    body_before: str = "",
    body_after: str = "",
    lang: str = "zh-CN",
) -> str:
    title_tag = f"<title>{title}</title>" if title is not None else ""
    desc_tag = f'<meta name="description" content="{description}">' if description is not None else ""
    h1_tag = f"<h1>{h1}</h1>" if h1 is not None else ""
    lang_attr = f' lang="{lang}"' if lang is not None else ""
    return (
        f"<!doctype html><html{lang_attr}><head><meta charset=\"utf-8\">{title_tag}{desc_tag}{head}</head>"
        f"<body>{body_before}<main><article>{h1_tag}{article}</article></main>{body_after}</body></html>"
    )


def check_map(report: dict) -> dict[str, dict]:
    return {check["id"]: check for check in report["checks"]}
