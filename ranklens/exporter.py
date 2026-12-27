"""Markdown / CSV / clipboard exports for completed RankLens reports."""

from __future__ import annotations

import csv
import io
from typing import Any

STATUS_LABELS = {"pass": "通过", "warn": "需改进", "fail": "未通过", "na": "不适用"}
CSV_COLUMNS = [
    "任务ID",
    "周次",
    "天数",
    "主题",
    "优先级",
    "任务",
    "具体做法",
    "验收标准",
    "建议负责人",
    "预计分钟",
    "关联审计项",
    "证据/备注",
]


def _md_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")


def _fence(text: str, language: str = "text") -> list[str]:
    longest = 0
    run = 0
    for ch in text:
        if ch == "`":
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    fence = "`" * max(3, longest + 1)
    return [f"{fence}{language}", text, fence]


def _source_label(report: dict) -> str:
    source = report.get("source") or {}
    return (
        source.get("label")
        or source.get("final_url")
        or source.get("input_url")
        or source.get("base_url")
        or "粘贴的 HTML"
    )


def _plan_markdown(report: dict) -> str:
    plan = report["plan"]
    lines: list[str] = [
        "## 五、30 天行动计划",
        "",
        f"**目标：** {plan['goal']}",
        "",
        f"- 基线分：{plan['baseline_score']} / 100；内部质量目标：≥ {plan['target_score']} / 100",
        f"- 任务总数：{plan['task_count']} 项；预计投入：约 {plan['total_hours']} 小时",
        f"- {plan['target_note']}",
        "",
    ]
    for week in plan["weeks"]:
        lines.extend(
            [
                f"### {week['label']}｜{week['theme']}（{week['days']}）",
                "",
                f"> {week['outcome']}",
                "",
            ]
        )
        for task in [t for t in plan["tasks"] if t["week"] == week["week"]]:
            lines.append(
                f"- [ ] **{task['id']}**｜{task['priority']}｜{task['day_label']}｜约 {task['estimated_minutes']} 分钟｜负责人：{task['owner']}"
            )
            lines.append(f"  - **任务：** {task['title']}")
            lines.append(f"  - **做法：** {task['detail']}")
            lines.append(f"  - **验收：** {task['acceptance']}")
            if task.get("evidence_note"):
                lines.append(f"  - **本次证据：** {task['evidence_note']}")
        lines.append("")
    lines.extend(["### 衡量口径", ""])
    lines.extend(f"- {item}" for item in plan["measurement"])
    lines.extend(["", "### 执行备注", ""])
    lines.extend(f"- {item}" for item in plan["notes"])
    lines.append("")
    return "\n".join(lines)


def export_plan_markdown(report: dict) -> str:
    plan = report["plan"]
    lines: list[str] = [
        f"# RankLens 30 天行动计划｜{_source_label(report)}",
        "",
        f"> {plan['target_note']}",
        "",
        f"**目标：** {plan['goal']}",
        "",
        f"- 基线分：{plan['baseline_score']} / 100；内部质量目标：≥ {plan['target_score']} / 100",
        f"- 任务总数：{plan['task_count']} 项；预计投入：约 {plan['total_hours']} 小时",
        "",
    ]
    plan_md = _plan_markdown(report)
    # Drop the report-section heading when exporting the plan on its own.
    plan_md = plan_md.replace("## 五、30 天行动计划\n\n", "", 1)
    lines.append(plan_md)
    return "\n".join(lines).rstrip() + "\n"


def _safe_csv_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return value
    text = str(value)
    if text and text[0] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + text
    return text


def export_plan_csv(report: dict) -> str:
    """Return RFC-4180-style CSV with a UTF-8 BOM and stable Chinese headers."""

    plan = report["plan"]
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for task in plan["tasks"]:
        writer.writerow(
            [
                _safe_csv_cell(task["id"]),
                _safe_csv_cell(task["week_label"]),
                _safe_csv_cell(task["day_label"]),
                _safe_csv_cell(task["week_theme"]),
                _safe_csv_cell(task["priority"]),
                _safe_csv_cell(task["title"]),
                _safe_csv_cell(task["detail"]),
                _safe_csv_cell(task["acceptance"]),
                _safe_csv_cell(task["owner"]),
                _safe_csv_cell(task["estimated_minutes"]),
                _safe_csv_cell(task.get("related_check") or ""),
                _safe_csv_cell(task.get("evidence_note") or ""),
            ]
        )
    return "\ufeff" + buffer.getvalue()


def _keyword_table(facts: dict) -> list[str]:
    stats = facts.get("keywords") or []
    if not stats:
        return ["未提供目标关键词；关键词相关检查按“不适用”处理，不计入得分。", ""]
    lines = [
        "| 关键词 | 标题 | 摘要 | H1 | 正文次数 | 观察密度 | 正文首次出现位置 |",
        "| --- | --- | --- | --- | ---: | ---: | --- |",
    ]
    for item in stats:
        first_pos = item.get("first_body_position_words")
        position = f"第 {first_pos} 个单位后" if first_pos is not None else "未出现"
        lines.append(
            "| "
            + " | ".join(
                [
                    _md_cell(item["keyword"]),
                    "✓" if item["in_title"] else "✗",
                    "✓" if item["in_meta"] else "✗",
                    "✓" if item["in_h1"] else "✗",
                    str(item["body_count"]),
                    f"{item['density_percent']}%",
                    position,
                ]
            )
            + " |"
        )
    lines.append("")
    lines.append("密度 = 关键词出现次数 × 关键词内容单位数 ÷ 正文内容单位数；中文按字、拉丁及其他文字按词计。仅作观察，不是排名公式。")
    lines.append("")
    return lines


def export_report_markdown(report: dict) -> str:
    summary = report["summary"]
    counts = summary["counts"]
    facts = report["facts"]
    page = facts["page"]
    brief = report["brief"]
    source = report.get("source") or {}
    lines: list[str] = [
        f"# RankLens 内容审计报告｜{_source_label(report)}",
        "",
        f"> {report['meta']['disclaimer']} 本报告由 RankLens {report['meta']['version']} 在本地确定性生成，未调用第三方 API。",
        "",
        "## 一、总览",
        "",
        f"- **综合得分：{summary['score']} / 100（{summary['grade']} · {summary['grade_label']}）**",
        f"- 口径：{summary['earned']} / {summary['applicable_points']} 个适用分值；不适用项不计分。",
        f"- 结论：{summary['headline']}",
        f"- 页面：{_md_cell(_source_label(report))}",
    ]
    if source.get("final_url"):
        lines.append(f"- 最终 URL：{source['final_url']}")
    lines.extend(
        [
            f"- 主关键词：{brief['focus_keyword']}（{'用户提供' if brief['keyword_source'] == 'user' else '未提供关键词，从标题/H1推断'}）",
            f"- 问题统计：P0 × {counts['P0']}、P1 × {counts['P1']}、P2 × {counts['P2']}；检查通过 {counts['passed']}、需改进 {counts['warned']}、未通过 {counts['failed']}、不适用 {counts['not_applicable']}。",
            "",
            "### 分类得分",
            "",
            "| 分类 | 名义权重 | 得分 | 实际得分 / 适用分值 | 通过 | 需改进 | 未通过 | 不适用 |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for category in report["categories"]:
        lines.append(
            f"| {_md_cell(category['label'])} | {category['weight']} | {category['score']} / 100 | "
            f"{category['earned']} / {category['applicable_points']} | {category['passed']} | {category['warned']} | "
            f"{category['failed']} | {category['not_applicable']} |"
        )
    lines.extend(
        [
            "",
            "名义权重合计 100；当关键词缺失、没有图片或无法识别 URL 时，对应检查标记为“不适用”并从分母剔除，因此适用分值可能小于 100。",
            "",
            "### 页面事实（仅来自已解析 HTML）",
            "",
            f"- 页面标题：{page['title'] or '（未发现）'}（显示宽度约 {page['title_width']}）",
            f"- Meta description：{page['meta_description'] or '（未发现）'}（显示宽度约 {page['meta_width']}）",
            f"- H1：{'；'.join(page['h1s']) if page['h1s'] else '（未发现）'}",
            f"- 正文内容单位：{page['word_count']}（主内容范围：{page['main_scope']}；中文按字、拉丁及其他文字按词）",
            f"- 语言：{page['html_lang'] or '（未声明）'}；canonical：{page['canonical'] or '（未发现）'}",
            f"- 可读性代理分：{page['readability']['score']} / 100（平均句长 {page['readability']['average_sentence_units']}、平均段长 {page['readability']['average_paragraph_units']} 个单位）",
            f"- JSON-LD：{'、'.join(facts['structured_data']['types']) if facts['structured_data']['types'] else '（未发现可解析类型）'}",
            "",
            "### 关键词覆盖",
            "",
        ]
    )
    lines.extend(_keyword_table(facts))
    lines.extend(["## 二、优先修复（P0 → P1 → P2）", ""])
    if not report["issues"]:
        lines.extend(["本次没有需要修复的未通过或需改进项。建议仍按 30 天计划完成人工复核与监测。", ""])
    for index, issue in enumerate(report["issues"], start=1):
        lines.extend(
            [
                f"### {index}. {issue['priority']}｜{issue['title']}",
                "",
                f"- 分类：{issue['category_label']}；状态：{STATUS_LABELS.get(issue['status'], issue['status'])}；损失分值：{issue['points_lost']}",
                "- 证据：",
            ]
        )
        lines.extend(f"  - {item}" for item in issue["evidence"])
        lines.extend(
            [
                f"- 影响：{issue['why']}",
                f"- 建议改法：{issue['fix']}",
                f"- 验收标准：{issue['acceptance']}",
            ]
        )
        if issue.get("suggested_copy"):
            lines.append("- 建议文案 / 写法（由页面信息与关键词生成，不是页面原文；复制前请核对事实）：")
            lines.append("")
            lines.extend(_fence(issue["suggested_copy"], "text"))
            lines.append("")
        else:
            lines.append("")

    lines.extend(
        [
            "## 三、内容简报",
            "",
            f"> {brief['generation_note']}",
            "",
            f"- 主关键词：**{brief['focus_keyword']}**（{'用户提供' if brief['keyword_source'] == 'user' else '推断，需人工确认'}）",
            f"- 建议标题：**{brief['suggested_title']}**（显示宽度 {brief['title_width']}）。{brief['title_rationale']}",
            f"- 建议摘要：{brief['suggested_meta_description']}（显示宽度 {brief['meta_width']}）。{brief['meta_rationale']}",
            f"- 建议 H1：**{brief['suggested_h1']}**。{brief['h1_rationale']}",
            "",
            "### 建议标题候选",
            "",
        ]
    )
    if brief.get("title_options"):
        lines.append("| 建议 | 显示宽度 | 含主关键词 | 说明 |")
        lines.append("| --- | ---: | --- | --- |")
        for option in brief["title_options"]:
            lines.append(
                f"| {_md_cell(option['text'])} | {option['display_width']} | {'是' if option['has_keyword'] else '否'} | {_md_cell(option['rationale'])} |"
            )
    else:
        lines.append("页面信息不足，暂未生成候选标题。")
    lines.extend(["", "### 建议大纲（H2 / H3）", ""])
    lines.extend(_fence(brief["outline_markdown"], "text"))
    lines.extend(["", "### FAQ 问题", ""])
    for item in brief["faq"]:
        origin = "页面已有" if item["source"] == "existing" else "建议新增"
        lines.append(f"- [{origin}] {item['question']} — {item['answer_hint']}")
    lines.extend(
        [
            "",
            "### 建议 Schema",
            "",
            f"- 主类型：**{brief['schema_type']}**；状态：{brief['schema_status']}；支持类型：{'、'.join(brief['schema_supporting']) if brief['schema_supporting'] else '无'}",
            f"- 说明：{brief['schema_rationale']}",
            f"- 注意：{brief['schema_note']}",
            "",
        ]
    )
    lines.extend(_fence(brief["schema_jsonld"], "json"))
    lines.extend(["", "### 站内链接建议", ""])
    lines.extend(brief["internal_links_markdown"].splitlines() or ["- 暂无建议"])
    lines.extend(
        [
            "",
            "### 开头直接回答",
            "",
            f"- 来源：{'页面已有内容' if brief['quick_answer']['source'] == 'existing' else '建议模板（方括号占位须用真实信息替换）'}；{brief['quick_answer']['label']}",
            "",
        ]
    )
    lines.extend(_fence(brief["quick_answer"]["text"], "text"))
    lines.extend(
        [
            "",
            "### 其他可复制片段",
            "",
            "**Social / Open Graph（替换占位 URL 与图片后再发布）**",
            "",
        ]
    )
    lines.extend(_fence(brief["social_snippet"], "html"))
    lines.extend(
        [
            "",
            f"**robots：** {brief['robots_note']}",
            "",
        ]
    )
    lines.extend(_fence(brief["robots_snippet"], "html"))
    lines.extend(
        [
            "",
            "**viewport**",
            "",
        ]
    )
    lines.extend(_fence(brief["viewport_snippet"], "html"))
    lines.extend(
        [
            "",
            f"**lang：** {brief['lang_note']}",
            "",
        ]
    )
    lines.extend(_fence(brief["lang_snippet"], "html"))
    lines.extend(
        [
            "",
            f"**canonical：** {brief['canonical_note']}",
            "",
        ]
    )
    lines.extend(_fence(brief["canonical_snippet"], "html"))
    lines.extend(
        [
            "",
            f"**作者署名模板：** {brief['author_byline_template']} — {brief['author_byline_note']}",
            "",
            f"**日期展示：** {brief['date_display_note']}",
            "",
            f"**信任入口：** {brief['trust_links_checklist']}",
            "",
            f"**图片 alt：** {brief['image_alt_example']}",
            "",
            f"**可核验证据：** {brief['evidence_checklist']}",
            "",
            "## 四、审计检查明细",
            "",
        ]
    )
    for category in report["categories"]:
        lines.extend(
            [
                f"### {category['label']}（{category['score']} / 100；{category['earned']} / {category['applicable_points']} 分）",
                "",
                "| 检查项 | 状态 | 得分 / 满分 | 证据 |",
                "| --- | --- | ---: | --- |",
            ]
        )
        for check in [c for c in report["checks"] if c["category"] == category["id"]]:
            points = "不适用" if check["status"] == "na" else f"{check['points']} / {check['max_points']}"
            evidence = "<br>".join(_md_cell(item) for item in check["evidence"])
            lines.append(
                f"| {_md_cell(check['title'])} | {STATUS_LABELS.get(check['status'], check['status'])} | {points} | {evidence} |"
            )
        lines.append("")

    lines.append(_plan_markdown(report))
    lines.extend(
        [
            "## 六、口径与限制",
            "",
            "- 本报告是对已返回 HTML 的启发式审计，不是 Google/Bing 官方诊断，也不预测或代表排名、流量或 AI 引用。",
            "- 通过 HTTP(S) 抓取时只获取服务器返回的初始 HTML，不执行 JavaScript，不等待懒加载，不登录，不绕过付费墙或反爬。",
            "- 词数、密度、标题/摘要宽度、可读性与 E-E-A-T 均为透明代理口径，并非平台官方算法；标题/摘要宽度不是像素级预览。",
            "- GEO 检查只识别直接回答、问句标题、量化表达与外链等线索，不验证事实真伪、来源权威性或 AI 平台实际引用。",
            "- JSON-LD 只做 JSON 语法与类型提取，不验证富媒体结果资格；Schema 不得标记页面上不存在的内容。",
            "- 实际收录、抓取、Core Web Vitals、外链质量、品牌与竞争格局需结合站长平台和人工研究，本工具未覆盖。",
            "",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def export_summary_text(report: dict) -> str:
    summary = report["summary"]
    counts = summary["counts"]
    issues = report["issues"]
    lines = [
        "RankLens 内容审计摘要",
        f"页面：{_source_label(report)}",
        f"综合得分：{summary['score']} / 100（{summary['grade']} · {summary['grade_label']}）",
        f"结论：{summary['headline']}",
        f"主关键词：{report['brief']['focus_keyword']}（{'用户提供' if report['brief']['keyword_source'] == 'user' else '推断'}）",
        f"问题：P0 × {counts['P0']}｜P1 × {counts['P1']}｜P2 × {counts['P2']}",
        "",
        "分类得分：",
    ]
    for category in report["categories"]:
        lines.append(f"- {category['label']}：{category['score']}/100（{category['earned']}/{category['applicable_points']}）")
    lines.append("")
    lines.append("最优先的修复：")
    for issue in issues[:5]:
        lines.append(f"- [{issue['priority']}] {issue['title']}")
    if not issues:
        lines.append("- 本次未发现需修复项；请按 30 天计划完成人工复核与监测。")
    lines.extend(
        [
            "",
            f"30 天内部质量目标：{report['plan']['baseline_score']} → ≥ {report['plan']['target_score']}（不是排名承诺）",
            "口径：本地启发式审计，仅基于已解析 HTML，不执行 JavaScript，不代表 Google/AI 平台排名或引用结果。",
        ]
    )
    return "\n".join(lines)


def build_exports(report: dict) -> dict:
    return {
        "report_markdown": export_report_markdown(report),
        "plan_markdown": export_plan_markdown(report),
        "plan_csv": export_plan_csv(report),
        "summary_text": export_summary_text(report),
    }
