"""Deterministic 30-day action plan generator."""

from __future__ import annotations

from collections import Counter

WEEKS = [
    {
        "week": 1,
        "label": "第 1 周",
        "days": "第 1–7 天",
        "theme": "基础修复与索引健康",
        "outcome": "关闭 P0 与基础缺口，让页面可被发现、可被正确理解。",
    },
    {
        "week": 2,
        "label": "第 2 周",
        "days": "第 8–14 天",
        "theme": "内容深度与搜索意图",
        "outcome": "围绕目标关键词补齐深度、结构与可扫描性。",
    },
    {
        "week": 3,
        "label": "第 3 周",
        "days": "第 15–21 天",
        "theme": "信任信号与 GEO 可引用性",
        "outcome": "补齐作者、日期、来源、信任入口、媒体与 Schema。",
    },
    {
        "week": 4,
        "label": "第 4 周",
        "days": "第 22–30 天",
        "theme": "发布、提交与 30 天复盘",
        "outcome": "上线修订，提交收录，建立可复测的可见性基线。",
    },
]

WEEK1_CHECK_IDS = {
    "title_present",
    "title_length",
    "keyword_title",
    "meta_present",
    "meta_length",
    "keyword_meta",
    "single_h1",
    "keyword_h1",
    "heading_hierarchy",
    "heading_coverage",
    "semantic_html",
    "canonical",
    "robots_meta",
    "viewport",
    "lang",
}

ACTION_TITLES = {
    "title_present": "补齐并定稿页面标题",
    "title_length": "把标题调整到合适的展示宽度",
    "keyword_title": "让标题自然命中主关键词",
    "meta_present": "撰写 meta description",
    "meta_length": "调整摘要到完整且不冗长的长度",
    "keyword_meta": "让摘要自然包含主关键词",
    "single_h1": "规范 H1 数量与页面主旨",
    "keyword_h1": "让 H1 命中主关键词",
    "heading_hierarchy": "修正标题层级与跳级",
    "heading_coverage": "补齐 H2 子主题",
    "semantic_html": "用语义化容器明确正文边界",
    "lang": "声明正确的页面语言",
    "keyword_body": "重写正文中的关键词使用",
    "content_depth": "扩写正文并补足信息增量",
    "readability": "拆分长句与密集段落",
    "scannability": "提升内容可扫描性",
    "link_depth": "补充上下文站内链接",
    "descriptive_anchors": "优化内链锚文本",
    "image_alt": "补齐图片替代文本",
    "canonical": "修正 canonical 声明",
    "robots_meta": "解除 meta robots 的索引/跟踪限制",
    "viewport": "修复移动端 viewport",
    "structured_data": "实现并校验 JSON-LD 结构化数据",
    "social_tags": "补齐 Open Graph 与 Twitter 卡片标签",
    "author_signal": "补充真实作者与相关资历",
    "date_signal": "补充真实发布或更新日期",
    "trust_pages": "补齐关于、联系与政策类信任入口",
    "answer_first": "在开头增加可直接引用的回答",
    "qa_structure": "建立可见的 FAQ 问答结构",
    "verifiable_evidence": "补充可核验的来源与数据",
}

OWNER_BY_CHECK = {
    "title_present": "内容编辑",
    "title_length": "内容编辑",
    "keyword_title": "内容编辑 + SEO",
    "meta_present": "内容编辑",
    "meta_length": "内容编辑",
    "keyword_meta": "内容编辑 + SEO",
    "single_h1": "内容编辑",
    "keyword_h1": "内容编辑 + SEO",
    "heading_hierarchy": "内容编辑",
    "heading_coverage": "内容编辑",
    "semantic_html": "开发 / 技术 SEO",
    "lang": "开发 / 技术 SEO",
    "keyword_body": "内容编辑 + SEO",
    "content_depth": "内容负责人",
    "readability": "内容编辑",
    "scannability": "内容编辑",
    "link_depth": "内容编辑 + SEO",
    "descriptive_anchors": "内容编辑 + SEO",
    "image_alt": "内容编辑 + 设计",
    "canonical": "开发 / 技术 SEO",
    "robots_meta": "开发 / 技术 SEO",
    "viewport": "开发 / 技术 SEO",
    "structured_data": "开发 / 技术 SEO",
    "social_tags": "开发 / 技术 SEO + 设计",
    "author_signal": "内容负责人 / 运营",
    "date_signal": "内容负责人 / 运营",
    "trust_pages": "运营 + 开发",
    "answer_first": "内容编辑",
    "qa_structure": "内容编辑",
    "verifiable_evidence": "内容编辑 / 研究",
}

EFFORT_BY_CHECK = {
    "title_present": 30,
    "title_length": 20,
    "keyword_title": 20,
    "meta_present": 30,
    "meta_length": 20,
    "keyword_meta": 20,
    "single_h1": 30,
    "keyword_h1": 20,
    "heading_hierarchy": 45,
    "heading_coverage": 45,
    "semantic_html": 30,
    "lang": 10,
    "keyword_body": 45,
    "content_depth": 90,
    "readability": 45,
    "scannability": 45,
    "link_depth": 45,
    "descriptive_anchors": 30,
    "image_alt": 45,
    "canonical": 30,
    "robots_meta": 20,
    "viewport": 20,
    "structured_data": 60,
    "social_tags": 30,
    "author_signal": 30,
    "date_signal": 20,
    "trust_pages": 45,
    "answer_first": 45,
    "qa_structure": 45,
    "verifiable_evidence": 60,
}


def _week_for_issue(issue: dict) -> int:
    if issue["priority"] == "P0":
        return 1
    if issue["id"] in WEEK1_CHECK_IDS:
        return 1
    if issue["category"] == "content":
        return 2
    return 3


def _std_task(
    tid: str,
    week: int,
    day: int,
    title: str,
    detail: str,
    acceptance: str,
    owner_role: str,
    minutes: int,
    priority: str = "P2",
) -> dict:
    return {
        "id": tid,
        "week": week,
        "day": day,
        "priority": priority,
        "title": title,
        "detail": detail,
        "acceptance": acceptance,
        "owner_role": owner_role,
        "owner": f"【待指定】{owner_role}",
        "estimated_minutes": minutes,
        "related_check": None,
        "evidence_note": "",
    }


def build_plan(summary: dict, issues: list[dict], facts: dict, brief: dict) -> dict:
    score = int(summary["score"])
    target_score = min(100, max(score + 10, score + round((100 - score) * 0.35)))
    if score >= 100:
        target_score = 100
    keyword = brief.get("focus_keyword") or "页面主题"
    keywords = [k for k in brief.get("keyword_list", []) if k]
    priority_rank = {"P0": 0, "P1": 1, "P2": 2}

    tasks: list[dict] = []
    for issue in issues:
        week = _week_for_issue(issue)
        evidence = issue.get("evidence") or []
        detail = issue["fix"]
        if evidence:
            detail += " 本次证据：" + "；".join(evidence[:2])
        tasks.append(
            {
                "id": "",
                "week": week,
                "day": 0,
                "priority": issue["priority"],
                "title": ACTION_TITLES.get(issue["id"], f"修复：{issue['title']}"),
                "detail": detail,
                "acceptance": issue["acceptance"] + " 修订后复跑 RankLens，确认该项通过或有明确豁免记录。",
                "owner_role": OWNER_BY_CHECK.get(issue["id"], "内容负责人"),
                "owner": f"【待指定】{OWNER_BY_CHECK.get(issue['id'], '内容负责人')}",
                "estimated_minutes": EFFORT_BY_CHECK.get(
                    issue["id"], {"P0": 60, "P1": 45, "P2": 30}.get(issue["priority"], 30)
                ),
                "related_check": issue["id"],
                "evidence_note": evidence[0] if evidence else "",
            }
        )

    # Standing tasks keep every week actionable even for an already strong page.
    tasks.append(
        _std_task(
            "W1-KICKOFF",
            1,
            1,
            "确认主关键词、目标读者与转化目标",
            f"与业务负责人确认本页的主关键词为「{keyword}」"
            + (
                "（当前来自用户输入）"
                if brief.get("keyword_source") == "user"
                else "（当前由标题/H1推断，需要人工确认）"
            )
            + "，并写清目标读者、他们的问题与本页唯一转化动作。若关键词不符合业务意图，先改关键词再改文案。",
            "形成一行页面目标：主关键词 + 目标读者 + 转化动作；所有参与者在同一版本上确认。",
            "增长 / 内容负责人",
            30,
            priority="P1",
        )
    )
    tasks.append(
        _std_task(
            "W2-DRAFT",
            2,
            8,
            "把简报大纲落到正文，补充原创信息增量",
            "按内容简报逐节检查 H2 下是否有具体步骤、例子、对比或判断标准。优先补充只有你方掌握的一线经验、真实案例或可核验数据；不要为凑字数重复常识，也不要编造案例。",
            "每个 H2 下至少有 1 个具体例子、步骤或判断标准；新增数据、案例均有可追溯来源或已获授权。",
            "内容负责人",
            60,
        )
    )
    tasks.append(
        _std_task(
            "W3-TRUST",
            3,
            15,
            "补齐作者/编辑流程与来源核验机制",
            "若已有作者信息，补充与主题相关的真实资历、作者页或编辑审核说明；为关键数字、引用与结论补上来源、口径与日期。建立季度复核清单，标记哪些主题需要更频繁的事实更新。",
            "页面可清楚回答“谁写的、依据是什么、何时更新、如何纠错”；关键数据可追溯到来源，未核实的数据已删除或标注待核实。",
            "内容负责人 / 研究",
            45,
        )
    )

    # Assign day numbers within each week.  Week 4 closing tasks have explicit days.
    for week_number in (1, 2, 3):
        week_tasks = [t for t in tasks if t["week"] == week_number]
        week_tasks.sort(
            key=lambda t: (
                priority_rank.get(t["priority"], 9),
                0 if t["related_check"] else 1,
                t["id"] == "W1-KICKOFF",
            )
        )
        count = len(week_tasks)
        start_day, end_day = {1: (1, 7), 2: (8, 14), 3: (15, 21)}[week_number]
        for index, task in enumerate(week_tasks):
            if task["id"] == "W1-KICKOFF":
                task["day"] = 1
            else:
                task["day"] = start_day + (index * (end_day - start_day)) // max(1, count)

    query_text = "、".join(keywords[:5]) if keywords else keyword
    tasks.extend(
        [
            _std_task(
                "W4-01",
                4,
                22,
                "发布前逐项复核修改与事实",
                f"按简报逐项修订后，以线上 URL 复跑 RankLens。本次基线为 {score} 分，内部质量目标为 ≥ {target_score} 分。逐条核对新增数字、引文、作者信息、日期与 Schema 都与页面可见内容一致；未关闭的 P0/P1 必须记录原因与截止日。",
                f"复跑分数达到内部目标（≥ {target_score}）或所有未达项有明确豁免；无未关闭的 P0；所有事实与引用可核对。",
                "内容负责人 + SEO",
                60,
                priority="P1",
            ),
            _std_task(
                "W4-02",
                4,
                24,
                "更新 sitemap 并提交规范 URL 重新抓取",
                "更新 XML sitemap 中本页的 lastmod；在 Google Search Console 与 Bing Webmaster Tools 中用 URL 检查/重新抓取功能提交规范 URL（人工操作）。若 canonical 或 URL 有变更，先修正内链、重定向与 sitemap。",
                "sitemap 包含最终规范 URL；站长平台显示已提交或已抓取；线上抽查 canonical、robots 指令与 HTTP 状态正确。",
                "开发 / SEO",
                30,
                priority="P1",
            ),
            _std_task(
                "W4-03",
                4,
                26,
                "建立搜索与 AI 回答的 30 天可见性基线",
                f"记录目标查询（{query_text}）在 Google Search Console 与 Bing Webmaster Tools 的展示、点击、CTR、平均排名；另选 5 个真实用户问题（如「{keyword}是什么」「{keyword}怎么做」「如何衡量{keyword}的效果」），在常用 AI 搜索/助手的新会话中记录品牌或本页 URL 是否被引用。固定地区、语言与日期，不刷量、不操纵评价。",
                "形成一页基线表：日期、渠道、查询或提示词、展示/点击/CTR/排名或是否引用、截图/备注；明确 30 天后按同一口径复测。",
                "增长 / SEO",
                45,
                priority="P1",
            ),
            _std_task(
                "W4-04",
                4,
                28,
                "巡检内链、CTA 与追踪链路",
                "逐个打开本页新增或修改的内链、信任页面与 CTA，确认目标可访问且锚文本与目标主题一致；完成一次真实用户路径（阅读 → 点击内链/CTA → 咨询/订阅/下载）。检查 UTM 或事件追踪不会改变 canonical，也不会误挡正确页面。",
                "所有新增内链与信任页面可访问且无错误锚文本；主 CTA 完成一次端到端测试；关键事件可在分析工具中看到。",
                "内容编辑 + 开发",
                30,
                priority="P2",
            ),
            _std_task(
                "W4-05",
                4,
                30,
                "30 天复盘：保留有效改动，决定下一轮",
                f"对照基线复盘 RankLens 分数（基线 {score} / 目标 {target_score}）、P0/P1 关闭率、Search Console 与 Bing 数据、以及 AI 引用抽查结果。保留有效修订，把未解决项转为下一周期不超过 5 项的任务。分数与引用抽查都是内部观察指标，不承诺排名、流量或 AI 引用增长。",
                "产出复盘记录与下一周期任务清单（≤5 项）；每项有数据依据、负责人和截止日；删除无效或重复动作。",
                "增长负责人",
                45,
                priority="P2",
            ),
        ]
    )

    tasks.sort(
        key=lambda t: (
            t["week"],
            t["day"],
            priority_rank.get(t["priority"], 9),
            0 if t["related_check"] else 1,
        )
    )
    for index, task in enumerate(tasks, start=1):
        task["id"] = task["id"] or f"W{task['week']}-{index:02d}"
        task["day_label"] = f"第 {task['day']} 天"
        task["owner_placeholder"] = True
        task["week_label"] = WEEKS[task["week"] - 1]["label"]
        task["week_theme"] = WEEKS[task["week"] - 1]["theme"]

    weeks_out: list[dict] = []
    for week in WEEKS:
        week_tasks = [t for t in tasks if t["week"] == week["week"]]
        weeks_out.append(
            {
                **week,
                "task_ids": [t["id"] for t in week_tasks],
                "task_count": len(week_tasks),
                "estimated_minutes": sum(t["estimated_minutes"] for t in week_tasks),
                "focus_checks": [t["title"] for t in week_tasks],
            }
        )
    counts = Counter(t["priority"] for t in tasks)
    total_minutes = sum(t["estimated_minutes"] for t in tasks)
    plan = {
        "baseline_score": score,
        "target_score": target_score,
        "goal": f"用 30 天把本页的 RankLens 审计分从 {score} 提升到 ≥ {target_score}，关闭可修复的 P0/P1 缺口，并建立可复测的搜索与 AI 可见性基线。",
        "target_note": "目标分为内部内容质量目标，基于当前审计缺口设定；不是排名、流量或 AI 引用承诺。",
        "weeks": weeks_out,
        "tasks": tasks,
        "task_count": len(tasks),
        "total_minutes": total_minutes,
        "total_hours": round(total_minutes / 60.0, 1),
        "priority_counts": {key: counts.get(key, 0) for key in ("P0", "P1", "P2")},
        "owner_placeholder": "【待指定】",
        "measurement": [
            f"RankLens 审计分：基线 {score} → 内部目标 ≥ {target_score}（同一输入与关键词口径）",
            "P0/P1 关闭率：逐项复跑确认，未关闭项记录负责人、原因与截止日",
            "搜索表现：Google Search Console 与 Bing Webmaster Tools 的展示、点击、CTR、平均排名（固定 28 天窗口对比）",
            "AI 可见性：固定 5 个真实问题，记录品牌/URL 是否被引用、引用页面与日期（样本小，仅作方向观察）",
            "转化与体验：主 CTA 完成率、内链点击、移动端可用性与真实用户反馈",
        ],
        "notes": [
            "owner 字段全部是待指定占位，请分配真实负责人后再执行。",
            "每周约 2–4 小时；若时间不足，先做 P0，再做 P1，P2 可进入下一周期。",
            "不要购买链接、批量生成低质页面或编造作者/数据/评价来追求排名。",
        ],
    }
    return plan
