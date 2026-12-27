import unittest

from ranklens.audit import analyze_page
from ranklens.engine import DEMO_URL, analyze_request
from tests.fixtures import check_map, demo_html, small_page


class AuditRuleTests(unittest.TestCase):
    def test_demo_known_strengths_and_three_warnings(self):
        report = analyze_request({"mode": "demo"})
        self.assertEqual(report["summary"]["score"], 95)
        self.assertEqual(report["summary"]["grade"], "A")
        self.assertEqual(report["summary"]["applicable_points"], 100)
        self.assertEqual(report["summary"]["counts"]["checks_total"], 30)
        checks = check_map(report)
        nonpass = sorted(c["id"] for c in report["checks"] if c["status"] not in {"pass", "na"})
        self.assertEqual(nonpass, ["heading_hierarchy", "image_alt", "social_tags"])
        self.assertTrue(all(checks[cid]["priority"] == "P2" for cid in nonpass))
        for cid in ("answer_first", "qa_structure", "verifiable_evidence", "author_signal", "date_signal", "trust_pages"):
            self.assertEqual(checks[cid]["status"], "pass", cid)
        self.assertEqual(report["summary"]["counts"]["P0"], 0)
        self.assertEqual(report["summary"]["counts"]["issues_total"], 3)

    def test_missing_title_description_and_h1_are_reported_with_priorities(self):
        html = small_page(
            title=None,
            description=None,
            h1=None,
            article="<p>只有一小段文字。</p>",
            lang=None,
        )
        report = analyze_page(html, keywords=["流程审计"])
        checks = check_map(report)
        self.assertEqual(checks["title_present"]["status"], "fail")
        self.assertEqual(checks["title_present"]["priority"], "P0")
        self.assertEqual(checks["meta_present"]["status"], "fail")
        self.assertEqual(checks["single_h1"]["status"], "fail")
        self.assertIn("H1 × 0", " ".join(checks["single_h1"]["evidence"]))
        self.assertEqual(checks["lang"]["status"], "fail")
        self.assertTrue(any("未找到非空" in item for item in checks["title_present"]["evidence"]))
        issue_ids = [issue["id"] for issue in report["issues"]]
        self.assertIn("title_present", issue_ids)
        self.assertEqual(report["issues"][0]["priority"], "P0")

    def test_multiple_h1_is_a_failure_with_actual_count(self):
        report = analyze_page(small_page(h1="第一标题</h1><h1>第二标题"), keywords=[])
        check = check_map(report)["single_h1"]
        self.assertEqual(check["status"], "fail")
        self.assertIn("H1 × 2", check["evidence"][0])
        self.assertIn("第一标题", " ".join(check["evidence"]))

    def test_heading_hierarchy_warns_once_and_fails_with_two_skips(self):
        one_skip = small_page(article="<h2>章节 A</h2><h4>跳级小节</h4><p>一段正文。</p>")
        check = check_map(analyze_page(one_skip))["heading_hierarchy"]
        self.assertEqual(check["status"], "warn")
        self.assertEqual(check["points"], 2)
        self.assertTrue(any("H2 → H4" in item for item in check["evidence"]))

        two_skips = small_page(
            article="<h2>A</h2><h4>B</h4><p>正文。</p><h2>C</h2><h5>D</h5><p>正文。</p>"
        )
        check = check_map(analyze_page(two_skips))["heading_hierarchy"]
        self.assertEqual(check["status"], "fail")
        self.assertTrue(any("2 处跳级" in item for item in check["evidence"]))

    def test_keyword_checks_are_na_without_keywords_and_excluded_from_denominator(self):
        report = analyze_page(demo_html(), keywords=[], base_url=DEMO_URL)
        checks = check_map(report)
        for cid in ("keyword_title", "keyword_h1", "keyword_body", "keyword_meta"):
            self.assertEqual(checks[cid]["status"], "na")
            self.assertFalse(checks[cid]["applicable"])
            self.assertEqual(checks[cid]["points"], 0)
        self.assertEqual(report["facts"]["keywords"], [])
        self.assertEqual(report["summary"]["applicable_points"], 87)
        self.assertEqual(report["summary"]["earned"], sum(c["points"] for c in report["checks"]))
        self.assertEqual(
            report["summary"]["score"],
            round(report["summary"]["earned"] * 100 / report["summary"]["applicable_points"]),
        )
        meta_cat = next(c for c in report["categories"] if c["id"] == "meta")
        content_cat = next(c for c in report["categories"] if c["id"] == "content")
        self.assertEqual(meta_cat["applicable_points"], 12)
        self.assertEqual(content_cat["applicable_points"], 15)

    def test_keyword_usage_and_density_are_measured_from_real_text(self):
        report = analyze_request({"mode": "demo"})
        stat = report["facts"]["keywords"][0]
        self.assertEqual(stat["keyword"], "B2B 内容营销")
        self.assertTrue(stat["in_title"] and stat["in_meta"] and stat["in_h1"])
        self.assertGreater(stat["body_count"], 0)
        self.assertTrue(0.2 <= stat["density_percent"] <= 3.0)
        self.assertEqual(check_map(report)["keyword_body"]["status"], "pass")

        stuffed = small_page(
            article="<h2>流程审计</h2><p>" + "流程审计 " * 40 + "</p>"
        )
        crowded = analyze_page(stuffed, keywords=["流程审计"])
        check = check_map(crowded)["keyword_body"]
        self.assertEqual(check["status"], "warn")
        self.assertEqual(check["points"], 2)
        self.assertGreater(crowded["facts"]["keywords"][0]["density_percent"], 3.0)
        self.assertTrue(any("偏高" in item for item in check["evidence"]))

    def test_link_classification_counts_and_generic_anchors(self):
        html = small_page(
            article=(
                '<p><a href="/a">点击这里</a> <a href="/a#x">了解更多</a> '
                '<a href="/b">查看 B 指南</a> <a href="/c">查看 C 指南</a> '
                '<a href="https://other.com/x">外部来源</a> '
                '<a href="mailto:x@example.com">邮件</a></p>'
            )
        )
        report = analyze_page(html, base_url="https://example.com/guide/page")
        facts = report["facts"]["links"]
        self.assertEqual(facts["internal_count"], 4)
        self.assertEqual(facts["internal_unique"], 3)
        self.assertEqual(facts["internal_content_unique"], 3)
        self.assertEqual(facts["external_count"], 1)
        self.assertEqual(facts["external_domains"], ["other.com"])
        self.assertEqual(facts["ignored"], 1)
        checks = check_map(report)
        self.assertEqual(checks["link_depth"]["status"], "warn")
        self.assertEqual(checks["link_depth"]["points"], 3)
        self.assertEqual(checks["descriptive_anchors"]["status"], "warn")
        self.assertEqual(checks["descriptive_anchors"]["points"], 1)
        self.assertEqual(len(facts["generic_anchors"]), 2)

        no_base = analyze_page(html, base_url=None)
        self.assertEqual(check_map(no_base)["link_depth"]["status"], "na")
        self.assertEqual(check_map(no_base)["descriptive_anchors"]["status"], "na")
        self.assertFalse(no_base["facts"]["links"]["classified"])

        www = analyze_page(small_page(article='<p><a href="https://example.com/a">A</a></p>'), base_url="https://www.example.com/x")
        self.assertEqual(www["facts"]["links"]["internal_count"], 1)
        self.assertEqual(www["facts"]["links"]["external_count"], 0)

    def test_image_alt_coverage_pass_warn_fail_and_na(self):
        two_of_four = small_page(article='<p>正文</p><img src="a" alt="图说"><img src="b"><img src="c" alt=""><img src="d" alt="图四">')
        check = check_map(analyze_page(two_of_four))["image_alt"]
        self.assertEqual(check["status"], "warn")
        self.assertEqual(check["points"], 2)
        self.assertTrue(any("2 个" in item or "50%" in item for item in check["evidence"]))
        self.assertEqual(analyze_page(small_page())["facts"]["images"]["total"], 0)
        self.assertEqual(check_map(analyze_page(small_page()))["image_alt"]["status"], "na")
        missing = small_page(article='<p>正文</p><img src="a"><img src="b">')
        self.assertEqual(check_map(analyze_page(missing))["image_alt"]["status"], "fail")

    def test_technical_defects_are_reported_individually(self):
        html = small_page(
            head=(
                '<meta name="robots" content="noindex, follow">'
                '<link rel="canonical" href="/page">'
                '<meta property="og:title" content="只有标题的分享卡">'
            )
        )
        checks = check_map(analyze_page(html, base_url="https://example.com/page"))
        self.assertEqual(checks["robots_meta"]["status"], "fail")
        self.assertEqual(checks["robots_meta"]["priority"], "P0")
        self.assertEqual(checks["canonical"]["status"], "warn")
        self.assertEqual(checks["social_tags"]["status"], "warn")
        self.assertEqual(checks["social_tags"]["points"], 1)
        self.assertEqual(checks["structured_data"]["status"], "fail")

        valid = small_page(head='<script type="application/ld+json">{"@context":"https://schema.org","@type":"Article"}</script>')
        self.assertEqual(check_map(analyze_page(valid))["structured_data"]["status"], "pass")

        invalid = small_page(head='<script type="application/ld+json">{bad json</script>')
        check = check_map(analyze_page(invalid))["structured_data"]
        self.assertEqual(check["status"], "warn")
        self.assertEqual(check["points"], 1)

        mixed = small_page(
            head=(
                '<script type="application/ld+json">{"@type":"Article"}</script>'
                '<script type="application/ld+json">{bad json</script>'
            )
        )
        check = check_map(analyze_page(mixed))["structured_data"]
        self.assertEqual(check["status"], "warn")
        self.assertEqual(check["points"], 2)
        self.assertTrue(any("解析失败" in item for item in check["evidence"]))

    def test_eeat_signals_are_heuristic_and_evidence_backed(self):
        good = small_page(
            head=(
                '<meta name="author" content="张三">'
                '<meta property="article:published_time" content="2026-01-02T08:00:00+08:00">'
            ),
            body_after='<footer><a href="/about">关于我们</a><a href="/contact">联系我们</a></footer>',
        )
        checks = check_map(analyze_page(good, base_url="https://example.com/page"))
        self.assertEqual(checks["author_signal"]["status"], "pass")
        self.assertEqual(checks["date_signal"]["status"], "pass")
        self.assertEqual(checks["trust_pages"]["status"], "pass")
        self.assertIn("张三", " ".join(checks["author_signal"]["evidence"]))
        self.assertIn("启发式", " ".join(checks["author_signal"]["evidence"]))

        bare = analyze_page(small_page(article="<p>正文内容，没有署名、日期或信任入口。</p>"))
        checks = check_map(bare)
        self.assertEqual(checks["author_signal"]["status"], "fail")
        self.assertEqual(checks["date_signal"]["status"], "fail")
        self.assertEqual(checks["trust_pages"]["status"], "fail")

        visible_byline = small_page(article="<p>作者：李四</p><p>正文内容。</p>")
        self.assertEqual(check_map(analyze_page(visible_byline))["author_signal"]["status"], "pass")

    def test_geo_direct_answer_question_structure_and_evidence(self):
        report = analyze_request({"mode": "demo"})
        checks = check_map(report)
        self.assertEqual(checks["answer_first"]["status"], "pass")
        self.assertEqual(checks["qa_structure"]["status"], "pass")
        self.assertEqual(checks["verifiable_evidence"]["status"], "pass")
        self.assertIn("快速回答", " ".join(checks["answer_first"]["evidence"]))
        self.assertEqual(report["facts"]["geo"]["question_headings"], [
            "B2B 内容营销和传统广告有什么区别？",
            "一套 B2B 内容营销体系通常需要多少人？",
            "多久能看到线索转化的效果？",
            "发布频率越高越好吗？",
        ])
        self.assertNotIn("怎么衡量：盯住 3 个先行指标", report["facts"]["geo"]["question_headings"])

        bare = analyze_page(small_page(article="<p>普通正文，没有直接回答块、问答或调研来源。</p>"))
        checks = check_map(bare)
        self.assertEqual(checks["answer_first"]["status"], "fail")
        self.assertEqual(checks["qa_structure"]["status"], "fail")
        self.assertEqual(checks["verifiable_evidence"]["status"], "fail")

        qa_only = small_page(
            article=(
                "<h2>流程审计要解决什么问题？</h2>"
                "<p>先画出从需求到交付的完整流程，再标出等待时间最长和返工最多的三个环节，并让执行者确认事实。</p>"
            )
        )
        checks = check_map(analyze_page(qa_only))
        self.assertEqual(checks["answer_first"]["status"], "pass")
        self.assertEqual(checks["qa_structure"]["status"], "warn")
        self.assertEqual(checks["qa_structure"]["points"], 1)

    def test_readability_proxy_flags_dense_unbroken_text(self):
        article = "".join(f"<p>{'流' * 70}。</p>" for _ in range(6))
        check = check_map(analyze_page(small_page(article=article)))["readability"]
        self.assertEqual(check["status"], "fail")
        self.assertEqual(check["points"], 0)
        self.assertIn("不是 Flesch", " ".join(check["evidence"]))
        self.assertLess(analyze_page(small_page(article=article))["facts"]["page"]["readability"]["score"], 45)


if __name__ == "__main__":
    unittest.main()
