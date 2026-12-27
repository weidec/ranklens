import unittest

from ranklens.extractor import extract_page
from tests.fixtures import demo_html, small_page


class ExtractorTests(unittest.TestCase):
    def test_demo_core_facts_are_extracted(self):
        page = extract_page(demo_html())
        self.assertIn("B2B 内容营销完整指南", page["title"])
        self.assertEqual(page["lang"], "zh-CN")
        self.assertEqual(page["main_scope"], "article")
        self.assertEqual(len([h for h in page["headings"] if h["level"] == 1]), 1)
        self.assertGreater(page["word_count"], 800)
        self.assertEqual(len(page["images"]), 2)
        self.assertEqual(page["jsonld_types"], ["Article", "FAQPage", "BreadcrumbList"])
        self.assertEqual(page["jsonld_errors"], [])
        self.assertEqual(page["meta_by_name"]["author"], "林知远")
        self.assertTrue(any("canonical" in tag["rel"] for tag in page["link_tags"]))

    def test_article_scope_excludes_site_chrome(self):
        page = extract_page(demo_html())
        self.assertIn("快速回答", page["main_text"])
        self.assertNotIn("内置演示样本", page["main_text"])
        self.assertNotIn("© 2026", page["main_text"])
        self.assertTrue(all(block["text"] for block in page["blocks"]))

    def test_hidden_tags_do_not_leak_into_main_text(self):
        html = (
            "<html><body><nav>导航内容</nav><article><h1>主标题</h1>"
            "<p>可见正文<span> 继续</span></p><script>var secret = '脚本不应出现';</script>"
            "<style>.x{color:red}</style><noscript>请启用脚本</noscript>"
            "<template><p>模板内容</p></template></article><footer>页脚内容</footer></body></html>"
        )
        page = extract_page(html)
        self.assertIn("可见正文 继续", page["main_text"])
        for hidden in ("secret", "脚本不应出现", "color:red", "请启用脚本", "模板内容", "导航内容", "页脚内容"):
            self.assertNotIn(hidden, page["main_text"])

    def test_jsonld_errors_and_multiple_blocks_are_reported(self):
        html = small_page(
            article=(
                '<p>正文</p><script type="application/ld+json">{"@type":"Article","headline":"A"}</script>'
                '<script type="application/ld+json">{"@type":"FAQPage", broken</script>'
            )
        )
        page = extract_page(html)
        self.assertEqual(page["jsonld_raw_count"], 2)
        self.assertEqual(page["jsonld_types"], ["Article"])
        self.assertEqual(len(page["jsonld_errors"]), 1)
        self.assertIn("JSON-LD 解析失败", page["jsonld_errors"][0])

    def test_alt_presence_and_anchor_context_are_distinguished(self):
        html = small_page(
            body_before='<nav><a href="/nav">导航链接</a></nav>',
            article=(
                '<p>正文 <a href="/ctx">上下文<span>链接</span></a></p>'
                '<img src="a.png" alt="有效说明"><img src="b.png" alt=""><img src="c.png">'
            ),
        )
        page = extract_page(html)
        self.assertEqual([image["alt"] for image in page["images"]], ["有效说明", "", None])
        self.assertEqual([anchor["content"] for anchor in page["anchors"]], [False, True])
        self.assertEqual(page["anchors"][1]["text"], "上下文链接")

    def test_malformed_markup_still_returns_deterministic_facts(self):
        html = "<html lang='en'><head><title>Broken</title></head><body><article><h1>Heading<p>Text without closers"
        first = extract_page(html)
        second = extract_page(html)
        self.assertEqual(first, second)
        self.assertTrue(first["title"])
        self.assertTrue(first["main_text"])


if __name__ == "__main__":
    unittest.main()
