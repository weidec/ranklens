import json
import unittest

from ranklens.engine import analyze_request
from ranklens.plan import build_plan
from tests.fixtures import demo_html, small_page


class BriefTests(unittest.TestCase):
    def test_demo_brief_keeps_strong_title_meta_and_h1(self):
        report = analyze_request({"mode": "demo"})
        page = report["facts"]["page"]
        brief = report["brief"]
        self.assertEqual(brief["keyword_source"], "user")
        self.assertEqual(brief["focus_keyword"], "B2B 内容营销")
        self.assertEqual(brief["suggested_title"], page["title"])
        self.assertEqual(brief["title_width"], page["title_width"])
        self.assertTrue(brief["title_options"][0]["recommended"])
        self.assertEqual(brief["title_options"][0]["text"], page["title"])
        self.assertEqual(brief["suggested_meta_description"], page["meta_description"])
        self.assertEqual(brief["meta_width"], page["meta_width"])
        self.assertEqual(brief["suggested_h1"], page["h1s"][0])
        self.assertIn("保留", brief["title_rationale"] + brief["meta_rationale"] + brief["h1_rationale"])
        self.assertEqual(brief["schema_type"], "Article")
        self.assertEqual(brief["schema_supporting"], [])
        self.assertEqual(brief["schema_status"], "present")
        schema = json.loads(brief["schema_jsonld"])
        self.assertEqual(schema["@type"], "Article")
        self.assertEqual(schema["author"]["name"], "林知远")
        self.assertIn("datePublished", schema)
        self.assertIn("dateModified", schema)

    def test_missing_quick_answer_and_faq_generate_clearly_marked_suggestions(self):
        report = analyze_request(
            {"mode": "html", "html": small_page(article="<p>这是一段简单的正文，没有直接回答或问答结构。</p>"), "keywords": ["流程审计"]}
        )
        brief = report["brief"]
        checks = {check["id"]: check["status"] for check in report["checks"]}
        self.assertEqual(checks["answer_first"], "fail")
        self.assertEqual(checks["qa_structure"], "fail")
        self.assertEqual(brief["quick_answer"]["source"], "template")
        self.assertTrue(brief["quick_answer"]["text"].startswith("快速回答：流程审计的核心是"))
        self.assertIn("【", brief["quick_answer"]["text"])
        self.assertEqual(len(brief["faq"]), 4)
        self.assertTrue(all(item["source"] == "suggested" for item in brief["faq"]))
        h2s = [item["text"] for item in brief["outline"] if item["level"] == 2]
        self.assertIn("快速回答", h2s)
        self.assertIn("常见问题（FAQ）", h2s)
        self.assertGreaterEqual(len(h2s), 3)
        self.assertTrue(any(item["source"] == "suggested" and item["note"] for item in brief["outline"]))
        self.assertIn("（建议补充）", brief["outline_markdown"])
        self.assertEqual(brief["faq_markdown"].count("\n") + 1, 4)
        self.assertIn("快速回答", brief["outline_markdown"])

    def test_howto_schema_is_selected_from_intent_and_contains_no_invented_author(self):
        html = small_page(
            title="如何做流程审计：完整步骤指南与团队协作检查清单",
            description="流程审计怎么做？这份指南拆解目标、步骤与常见问题，帮助团队用检查清单完成一次可复盘的流程审计，并建立持续改进机制。",
            h1="如何做流程审计",
            article="<p>先确定范围，再访谈执行者并验证样本。</p>",
        )
        report = analyze_request({"mode": "html", "html": html, "keywords": ["流程审计"]})
        brief = report["brief"]
        self.assertEqual(brief["schema_type"], "HowTo")
        self.assertEqual(brief["schema_status"], "missing")
        self.assertIn("FAQPage", brief["schema_supporting"])
        self.assertIn("BreadcrumbList", brief["schema_supporting"])
        schema = json.loads(brief["schema_jsonld"])
        self.assertEqual(schema["@type"], "HowTo")
        self.assertEqual(len(schema["step"]), 3)
        self.assertNotIn("author", schema)
        self.assertNotIn("datePublished", schema)
        self.assertTrue(all("【" in step["name"] for step in schema["step"]))
        self.assertIn("FAQPage", brief["schema_rationale"])

    def test_meta_is_generated_with_keywords_when_missing_and_stays_in_width_guide(self):
        html = small_page(description=None, article="<h2>流程审计的范围</h2><p>正文。</p><h2>访谈执行者</h2><p>正文。</p><h2>复盘改进项</h2><p>正文。</p>")
        report = analyze_request({"mode": "html", "html": html, "keywords": ["流程审计"]})
        brief = report["brief"]
        self.assertIn("流程审计", brief["suggested_meta_description"])
        self.assertTrue(120 <= brief["meta_width"] <= 320)
        self.assertNotIn("…", brief["suggested_meta_description"])
        self.assertEqual(brief["meta_rationale"], "由主关键词、现有 H2 主题与建议结构确定性组合，不含未经验证的数据")
        self.assertIn("范围", brief["suggested_meta_description"])

    def test_title_and_h1_suggestions_add_missing_keyword_without_inventing_facts(self):
        html = small_page(
            title="每周增长复盘：团队协作与交付质量提升方法",
            description=None,
            h1="每周增长复盘",
            article="<p>先记录事实，再约定下周的改进行动。</p>",
        )
        report = analyze_request({"mode": "html", "html": html, "keywords": ["流程审计"]})
        brief = report["brief"]
        self.assertIn("流程审计", brief["suggested_title"])
        self.assertNotEqual(brief["suggested_title"], report["facts"]["page"]["title"])
        self.assertIn("流程审计", brief["suggested_h1"])
        self.assertTrue(brief["title_options"][0]["has_keyword"])
        self.assertTrue(brief["title_options"][0]["recommended"])
        # The suggestion may only combine the keyword with existing title/H1 material.
        self.assertTrue("每周增长复盘" in brief["suggested_h1"] or "每周增长复盘" in brief["suggested_title"])
        self.assertTrue(brief["title_rationale"] or brief["h1_rationale"])

    def test_internal_link_ideas_distinguish_existing_targets_from_proposals(self):
        demo = analyze_request({"mode": "demo"})
        ideas = demo["brief"]["internal_links"]
        existing = [idea for idea in ideas if idea["url"]]
        proposed = [idea for idea in ideas if not idea["url"]]
        self.assertGreaterEqual(len(existing), 4)
        self.assertTrue(all(idea["source"] == "existing" for idea in existing))
        self.assertTrue(all(idea["url"].startswith("https://beian.example/") for idea in existing))
        self.assertGreaterEqual(len(proposed), 1)
        self.assertTrue(all("主题页" in idea["target"] for idea in proposed))
        self.assertIn("[建议确认/新建]", demo["brief"]["internal_links_markdown"])
        self.assertIn("[已有站内目标]", demo["brief"]["internal_links_markdown"])

        bare = analyze_request({"mode": "html", "html": small_page(), "keywords": ["流程审计"]})
        self.assertTrue(all(not idea["url"] for idea in bare["brief"]["internal_links"]))
        self.assertNotIn("[已有站内目标]", bare["brief"]["internal_links_markdown"])

    def test_suggested_copy_is_attached_to_every_issue_and_prioritized_fixes(self):
        report = analyze_request({"mode": "demo"})
        brief = report["brief"]
        self.assertEqual(len(brief["prioritized_fixes"]), len(report["issues"]))
        for issue in report["issues"]:
            self.assertTrue(issue["suggested_copy"])
            self.assertTrue(issue["copy_note"])
            self.assertIn(issue["id"], [fix["id"] for fix in brief["prioritized_fixes"] if fix["suggested_copy"]])
        by_id = {issue["id"]: issue for issue in report["issues"]}
        self.assertEqual(by_id["heading_hierarchy"]["suggested_copy"], brief["outline_markdown"])
        self.assertEqual(by_id["image_alt"]["suggested_copy"], brief["image_alt_example"])
        self.assertEqual(by_id["social_tags"]["suggested_copy"], brief["social_snippet"])
        self.assertIn("og:title", brief["social_snippet"])
        self.assertIn("twitter:card", brief["social_snippet"])
        self.assertIn("your-domain.example", brief["social_snippet"])
        json.dumps(report, ensure_ascii=False)


class PlanTests(unittest.TestCase):
    def test_plan_has_four_weeks_tasks_owner_placeholders_and_exports(self):
        report = analyze_request({"mode": "demo"})
        plan = report["plan"]
        self.assertEqual([week["week"] for week in plan["weeks"]], [1, 2, 3, 4])
        self.assertEqual(plan["baseline_score"], 95)
        self.assertGreaterEqual(plan["target_score"], 95)
        self.assertLessEqual(plan["target_score"], 100)
        self.assertEqual(plan["task_count"], len(plan["tasks"]))
        self.assertEqual(plan["total_minutes"], sum(task["estimated_minutes"] for task in plan["tasks"]))
        self.assertEqual(plan["total_hours"], round(plan["total_minutes"] / 60, 1))
        self.assertEqual(sum(week["task_count"] for week in plan["weeks"]), plan["task_count"])
        ids = [task["id"] for task in plan["tasks"]]
        self.assertEqual(len(ids), len(set(ids)))
        for task in plan["tasks"]:
            self.assertIn(task["week"], {1, 2, 3, 4})
            self.assertTrue(1 <= task["day"] <= 30)
            self.assertTrue(task["owner"].startswith("【待指定】"))
            self.assertTrue(task["owner_placeholder"])
            self.assertIn(task["priority"], {"P0", "P1", "P2"})
            self.assertTrue(task["title"] and task["detail"] and task["acceptance"])
            self.assertEqual(task["week_label"], f"第 {task['week']} 周")
        for standard in ("W1-KICKOFF", "W2-DRAFT", "W3-TRUST", "W4-01", "W4-02", "W4-03", "W4-04", "W4-05"):
            self.assertIn(standard, ids)
        related = [task["related_check"] for task in plan["tasks"] if task["related_check"]]
        self.assertEqual(sorted(related), sorted(issue["id"] for issue in report["issues"]))
        self.assertTrue(all(week["task_count"] >= 1 for week in plan["weeks"]))
        self.assertIn("不是排名", plan["target_note"])
        json.dumps(plan, ensure_ascii=False)

    def test_priority_p0_issue_tasks_are_scheduled_in_week_one(self):
        html = small_page(
            title=None,
            description=None,
            h1=None,
            article="<p>只有一小段。</p>",
            head='<meta name="robots" content="noindex, nofollow">',
        )
        report = analyze_request({"mode": "html", "html": html, "keywords": ["流程审计"]})
        p0_ids = {issue["id"] for issue in report["issues"] if issue["priority"] == "P0"}
        self.assertIn("title_present", p0_ids)
        self.assertIn("robots_meta", p0_ids)
        by_check = {task["related_check"]: task for task in report["plan"]["tasks"] if task["related_check"]}
        for check_id in p0_ids:
            self.assertEqual(by_check[check_id]["week"], 1, check_id)
        general = [task for task in report["plan"]["tasks"] if not task["related_check"]]
        self.assertGreaterEqual(len(general), 8)
        self.assertTrue(all(task["week"] == 4 for task in general if task["id"].startswith("W4-")))

    def test_plan_still_has_actionable_work_when_there_are_no_issues(self):
        brief = {"focus_keyword": "流程审计", "keyword_source": "user", "keyword_list": ["流程审计"]}
        plan = build_plan({"score": 100}, [], {}, brief)
        self.assertEqual(plan["task_count"], 8)
        self.assertEqual([week["task_count"] for week in plan["weeks"]], [1, 1, 1, 5])
        self.assertEqual(plan["target_score"], 100)
        self.assertTrue(all(task["owner"].startswith("【待指定】") for task in plan["tasks"]))
        self.assertTrue(all(week["task_count"] >= 1 for week in plan["weeks"]))


if __name__ == "__main__":
    unittest.main()
