import json
import unittest

from ranklens.audit import CATEGORIES
from ranklens.engine import analyze_request
from tests.fixtures import demo_html, small_page


class ScoringTests(unittest.TestCase):
    def test_weights_points_and_category_rollups_are_consistent(self):
        report = analyze_request({"mode": "demo"})
        self.assertEqual(sum(category["weight"] for category in CATEGORIES), 100)
        self.assertEqual(sum(category["weight"] for category in report["categories"]), 100)
        for category in report["categories"]:
            rows = [check for check in report["checks"] if check["category"] == category["id"]]
            self.assertEqual(sum(row["max_points"] for row in rows), category["weight"], category["id"])
            self.assertEqual(category["earned"], sum(row["points"] for row in rows))
            self.assertEqual(category["applicable_points"], sum(row["max_points"] for row in rows if row["applicable"]))
            self.assertEqual(category["score"], round(100 * category["earned"] / category["applicable_points"]))
        for check in report["checks"]:
            self.assertGreaterEqual(check["points"], 0)
            self.assertLessEqual(check["points"], check["max_points"])
            if check["status"] == "pass":
                self.assertEqual(check["points"], check["max_points"])
            if check["status"] == "fail":
                self.assertEqual(check["points"], 0)
            if check["status"] == "warn":
                self.assertGreater(check["points"], 0)
                self.assertLess(check["points"], check["max_points"])
            if check["status"] == "na":
                self.assertFalse(check["applicable"])
                self.assertEqual(check["points"], 0)
                self.assertIsNone(check["priority"])
        summary = report["summary"]
        self.assertEqual(summary["score"], 95)
        self.assertEqual(summary["earned"], 95)
        self.assertEqual(summary["applicable_points"], 100)
        self.assertEqual(summary["score"], round(100 * summary["earned"] / summary["applicable_points"]))
        self.assertEqual(summary["grade"], "A")
        self.assertEqual(summary["grade_label"], "优秀")

    def test_full_report_is_byte_for_byte_deterministic(self):
        first = analyze_request({"mode": "demo", "keywords": ["B2B 内容营销", "内容营销策略", "线索转化"]})
        second = analyze_request({"mode": "demo", "keywords": ["B2B 内容营销", "内容营销策略", "线索转化"]})
        self.assertEqual(
            json.dumps(first, ensure_ascii=False, sort_keys=True),
            json.dumps(second, ensure_ascii=False, sort_keys=True),
        )
        payload = {"mode": "html", "html": demo_html(), "keywords": "B2B 内容营销，内容营销策略, 线索转化", "base_url": "https://beian.example/guides/b2b-content-marketing"}
        third = analyze_request(payload)
        fourth = analyze_request(payload)
        self.assertEqual(json.dumps(third, ensure_ascii=False, sort_keys=True), json.dumps(fourth, ensure_ascii=False, sort_keys=True))
        self.assertEqual(third["summary"]["score"], 95)

    def test_na_checks_reduce_denominator_and_links_media_can_be_zero_applicable(self):
        report = analyze_request({"mode": "html", "html": small_page(), "keywords": ["流程审计"]})
        applicable = {check["id"]: check["applicable"] for check in report["checks"]}
        self.assertFalse(applicable["link_depth"])
        self.assertFalse(applicable["descriptive_anchors"])
        self.assertFalse(applicable["image_alt"])
        self.assertEqual(report["summary"]["applicable_points"], 88)
        self.assertEqual(report["summary"]["earned"], sum(check["points"] for check in report["checks"]))
        self.assertEqual(
            report["summary"]["score"],
            round(100 * report["summary"]["earned"] / report["summary"]["applicable_points"]),
        )
        links_media = next(category for category in report["categories"] if category["id"] == "links_media")
        self.assertEqual(links_media["applicable_points"], 0)
        self.assertEqual(links_media["score"], 0)
        self.assertEqual(links_media["earned"], 0)
        self.assertEqual(links_media["not_applicable"], 3)

    def test_issues_are_sorted_and_match_nonpass_checks(self):
        report = analyze_request({"mode": "html", "html": small_page(title=None, h1=None, article="<p>太短。</p>"), "keywords": ["流程审计"]})
        order = {"P0": 0, "P1": 1, "P2": 2}
        priorities = [order[issue["priority"]] for issue in report["issues"]]
        self.assertEqual(priorities, sorted(priorities))
        checks = {check["id"]: check for check in report["checks"]}
        expected = {check["id"] for check in report["checks"] if check["status"] in {"warn", "fail"}}
        issue_ids = [issue["id"] for issue in report["issues"]]
        self.assertEqual(len(issue_ids), len(set(issue_ids)))
        self.assertEqual(set(issue_ids), expected)
        for issue in report["issues"]:
            check = checks[issue["id"]]
            self.assertEqual(issue["priority"], check["priority"])
            self.assertEqual(issue["points_lost"], check["max_points"] - check["points"])
            self.assertTrue(issue["evidence"])
            self.assertTrue(issue["fix"])
            self.assertTrue(issue["acceptance"])
        self.assertEqual(report["summary"]["top_fix"], report["issues"][0]["title"])
        self.assertEqual(report["summary"]["counts"]["issues_total"], len(report["issues"]))
        self.assertEqual(
            report["summary"]["counts"]["issues_total"],
            sum(report["summary"]["counts"][key] for key in ("P0", "P1", "P2")),
        )


if __name__ == "__main__":
    unittest.main()
