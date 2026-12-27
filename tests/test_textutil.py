import unittest

from ranklens.textutil import (
    contains_keyword,
    count_keyword,
    display_width,
    normalize_space,
    snippet,
    truncate_display,
    word_units,
)


class TextUtilTests(unittest.TestCase):
    def test_word_units_counts_cjk_characters_and_latin_tokens(self):
        self.assertEqual(word_units("B2B 内容营销"), 5)
        self.assertEqual(word_units("Hello world 你好 2026"), 5)
        self.assertEqual(word_units(""), 0)
        self.assertEqual(word_units("——！？"), 0)

    def test_display_width_estimates_wide_and_narrow_characters(self):
        self.assertEqual(display_width("中文AB"), 6)
        self.assertEqual(display_width(""), 0)
        self.assertGreater(display_width("内容营销"), display_width("content"))

    def test_snippet_and_truncate_do_not_exceed_budget(self):
        self.assertEqual(normalize_space("  a\n\t b  "), "a b")
        self.assertEqual(snippet("abcdefgh", 5), "abcd…")
        self.assertEqual(len(snippet("短文本", 10)), 3)
        self.assertLessEqual(display_width(truncate_display("中文内容营销测试", 8)), 8)
        self.assertTrue(truncate_display("中文内容营销测试", 8).endswith("…"))

    def test_keyword_matching_is_casefolded_and_non_overlapping(self):
        self.assertTrue(contains_keyword("B2B 内容营销", "b2b 内容营销".upper()))
        self.assertFalse(contains_keyword("", "seo"))
        self.assertEqual(count_keyword("SEO seo SEO", "seo"), 3)
        self.assertEqual(count_keyword("aaaaa", "aaa"), 1)
        self.assertEqual(count_keyword("anything", ""), 0)


if __name__ == "__main__":
    unittest.main()
