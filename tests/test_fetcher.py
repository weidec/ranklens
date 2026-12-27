import time
import unittest

from ranklens.fetcher import FetchError, SafeFetcher
from tests.helpers import fixture_server


class FetchValidationTests(unittest.TestCase):
    def test_non_http_schemes_are_rejected(self):
        fetcher = SafeFetcher(timeout=0.3)
        for url in ("file:///C:/Windows/win.ini", "ftp://example.com/file", "javascript:alert(1)", "data:text/html,<h1>x</h1>"):
            with self.subTest(url=url):
                with self.assertRaises(FetchError) as ctx:
                    fetcher.fetch(url)
                self.assertEqual(ctx.exception.code, "unsupported_scheme")

    def test_malformed_urls_credentials_and_bad_ports_are_rejected(self):
        fetcher = SafeFetcher(timeout=0.3)
        for url in (
            "",
            "   ",
            "http://",
            "http://user:password@example.com/",
            "http://example.com:99999/",
            "http://exa mple.com/",
            "http://example.com/a\nb",
        ):
            with self.subTest(url=url):
                with self.assertRaises(FetchError) as ctx:
                    fetcher.fetch(url)
                self.assertEqual(ctx.exception.code, "invalid_url")

    def test_private_loopback_and_link_local_targets_are_blocked_by_default(self):
        fetcher = SafeFetcher(timeout=0.3)
        for url in (
            "http://127.0.0.1:9/",
            "http://localhost:9/",
            "http://[::1]:9/",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/",
            "http://192.168.1.1/",
            "http://0.0.0.0:9/",
            "http://100.64.0.1/",
            "http://[::ffff:127.0.0.1]:9/",
        ):
            with self.subTest(url=url):
                with self.assertRaises(FetchError) as ctx:
                    fetcher.fetch(url)
                self.assertEqual(ctx.exception.code, "blocked_host")
                self.assertEqual(ctx.exception.to_dict()["code"], "blocked_host")


class FetchTransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._fixture_ctx = fixture_server()
        cls.fixture = cls._fixture_ctx.__enter__()
        cls.base = cls.fixture.base_url

    @classmethod
    def tearDownClass(cls):
        cls._fixture_ctx.__exit__(None, None, None)

    def fetcher(self, **overrides):
        options = {"timeout": 2.0, "max_bytes": 200_000, "max_redirects": 4, "allow_private_network": True}
        options.update(overrides)
        return SafeFetcher(**options)

    def test_fetches_html_and_follows_relative_redirects(self):
        page = self.fetcher().fetch(self.base + "/redirect/2")
        self.assertEqual(page.status, 200)
        self.assertEqual(page.requested_url, self.base + "/redirect/2")
        self.assertEqual(page.final_url, self.base + "/page")
        self.assertEqual(page.redirects, 2)
        self.assertEqual(page.media_type, "text/html")
        self.assertEqual(page.charset, "utf-8")
        self.assertIn("流程审计指南", page.html)
        self.assertGreater(page.bytes, 500)
        self.assertGreaterEqual(page.network_bytes, page.bytes)

    def test_redirect_limit_is_enforced_for_chains_and_loops(self):
        with self.assertRaises(FetchError) as ctx:
            self.fetcher(max_redirects=2).fetch(self.base + "/redirect/3")
        self.assertEqual(ctx.exception.code, "too_many_redirects")
        with self.assertRaises(FetchError) as ctx:
            self.fetcher(max_redirects=5).fetch(self.base + "/loop")
        self.assertEqual(ctx.exception.code, "too_many_redirects")
        self.assertEqual(self.fetcher(max_redirects=3).fetch(self.base + "/redirect/3").final_url, self.base + "/page")

    def test_content_type_http_errors_and_empty_body_are_distinct_errors(self):
        cases = (
            ("/binary", "unsupported_content_type", None),
            ("/notfound", "http_error", 404),
            ("/empty", "empty_body", None),
        )
        for path, code, status in cases:
            with self.subTest(path=path):
                with self.assertRaises(FetchError) as ctx:
                    self.fetcher().fetch(self.base + path)
                self.assertEqual(ctx.exception.code, code)
                if status is not None:
                    self.assertEqual(ctx.exception.status, status)

    def test_response_body_limit_is_enforced(self):
        with self.assertRaises(FetchError) as ctx:
            self.fetcher(max_bytes=1024).fetch(self.base + "/big")
        self.assertEqual(ctx.exception.code, "too_large")
        with self.assertRaises(FetchError) as ctx:
            self.fetcher(max_bytes=50).fetch(self.base + "/page")
        self.assertEqual(ctx.exception.code, "too_large")

    def test_timeout_is_enforced(self):
        start = time.monotonic()
        with self.assertRaises(FetchError) as ctx:
            self.fetcher(timeout=0.1).fetch(self.base + "/slow")
        elapsed = time.monotonic() - start
        self.assertEqual(ctx.exception.code, "timeout")
        self.assertLess(elapsed, 1.5)

    def test_gzip_and_non_utf8_charset_are_decoded(self):
        zipped = self.fetcher().fetch(self.base + "/gzip")
        self.assertIn("压缩页面", zipped.html)
        self.assertEqual(zipped.charset, "utf-8")
        gbk = self.fetcher().fetch(self.base + "/gbk")
        self.assertIn("中文编码测试", gbk.html)
        self.assertEqual(gbk.charset.lower(), "gbk")

    def test_allow_private_network_is_required_for_local_fixture(self):
        with self.assertRaises(FetchError) as ctx:
            SafeFetcher(timeout=1.0).fetch(self.base + "/page")
        self.assertEqual(ctx.exception.code, "blocked_host")
        # The explicit test-only allowance succeeds.
        self.assertEqual(self.fetcher().fetch(self.base + "/page").status, 200)


if __name__ == "__main__":
    unittest.main()
