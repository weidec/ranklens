import http.client
import json
import threading
import unittest
from contextlib import contextmanager

from ranklens.config import Config
from ranklens.server import make_server
from tests.helpers import fixture_server, http_request


@contextmanager
def ranklens_server(**config_kwargs):
    server = make_server(Config(port=0, **config_kwargs))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._server_ctx = ranklens_server()
        cls.server, cls.base = cls._server_ctx.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._server_ctx.__exit__(None, None, None)

    def post(self, payload, headers=None):
        _status, _headers, raw = http_request("POST", self.base + "/api/analyze", payload, headers=headers)
        return _status, _headers, json.loads(raw.decode("utf-8")), raw

    def test_health_static_assets_and_security_headers(self):
        status, headers, raw = http_request("GET", self.base + "/api/health")
        data = json.loads(raw.decode("utf-8"))
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["name"], "RankLens")
        self.assertEqual(data["bind"], "127.0.0.1")
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertNotIn("allow_private_network_for_tests", json.dumps(data))
        lowered = {key.lower(): value for key, value in headers.items()}
        self.assertIn("default-src 'self'", lowered["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", lowered["content-security-policy"])
        self.assertEqual(lowered["x-content-type-options"], "nosniff")
        self.assertEqual(lowered["x-frame-options"], "DENY")
        self.assertEqual(lowered["cache-control"], "no-store")

        status, headers, raw = http_request("GET", self.base + "/")
        lowered = {key.lower(): value for key, value in headers.items()}
        self.assertEqual(status, 200)
        self.assertTrue(lowered["content-type"].startswith("text/html"))
        self.assertIn("RankLens", raw.decode("utf-8"))
        self.assertIn("default-src 'self'", lowered["content-security-policy"])
        for path, expected_type in (("/styles.css", "text/css"), ("/app.js", "text/javascript"), ("/favicon.svg", "image/svg+xml")):
            status, headers, raw = http_request("GET", self.base + path)
            self.assertEqual(status, 200, path)
            self.assertTrue({k.lower(): v for k, v in headers.items()}["content-type"].startswith(expected_type), path)
            self.assertGreater(len(raw), 50, path)

    def test_unknown_routes_traversal_and_head(self):
        status, headers, raw = http_request("GET", self.base + "/api/does-not-exist")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw.decode("utf-8"))["error"]["code"], "not_found")
        status, _headers, raw = http_request("GET", self.base + "/no-such-page")
        self.assertEqual(status, 404)
        self.assertEqual(raw, b"Not Found")

        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        try:
            connection.request("GET", "/../README.md")
            response = connection.getresponse()
            self.assertEqual(response.status, 404)
            response.read()
        finally:
            connection.close()

        status, headers, raw = http_request("HEAD", self.base + "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(raw, b"")
        self.assertGreater(int({k.lower(): v for k, v in headers.items()}["content-length"]), 0)

    def test_demo_analyze_contract_and_byte_determinism(self):
        payload = {"mode": "demo", "keywords": ["B2B 内容营销", "内容营销策略", "线索转化"]}
        status, headers, report, raw = self.post(payload)
        self.assertEqual(status, 200)
        self.assertTrue({k.lower(): v for k, v in headers.items()}["content-type"].startswith("application/json"))
        self.assertEqual({k.lower(): v for k, v in headers.items()}["cache-control"], "no-store")
        for key in ("meta", "source", "summary", "categories", "checks", "issues", "facts", "brief", "plan", "exports"):
            self.assertIn(key, report)
        self.assertEqual(report["summary"]["score"], 95)
        self.assertEqual(report["source"]["type"], "demo")
        self.assertTrue(report["source"]["is_fictional"])
        self.assertEqual(len(report["exports"]), 4)
        self.assertIn("30 天行动计划", report["exports"]["report_markdown"])
        status2, _headers2, _report2, raw2 = self.post(payload)
        self.assertEqual(status2, 200)
        self.assertEqual(raw, raw2)

    def test_html_mode_contract_and_keyword_normalization(self):
        html = (
            '<!doctype html><html lang="zh-CN"><head><title>流程审计指南：让内容团队减少返工并提升交付质量</title>'
            '<meta name="description" content="流程审计指南帮助你找出内容生产中的重复审批、责任不清与标准缺失，并提供可以套用的检查清单、复盘方法和 30 天改进计划。">'
            '</head><body><article><h1>流程审计指南</h1><p>流程审计帮助团队找出重复审批。先记录每个环节的等待时间，再和负责人确认优先级。</p></article></body></html>'
        )
        report = None
        status, _headers, report, _raw = self.post(
            {"mode": "html", "html": html, "base_url": "https://example.com/guide/audit", "keywords": "流程审计，流程审计, 流程 审计"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(report["source"]["type"], "html")
        self.assertEqual(report["source"]["bytes"], len(html.encode("utf-8")))
        self.assertEqual(report["facts"]["keywords"][0]["keyword"], "流程审计")
        self.assertEqual(len(report["facts"]["keywords"]), 2)  # casefold dedupe keeps "流程审计" and "流程 审计"
        self.assertEqual(report["source"]["label"], report["facts"]["page"]["title"])
        self.assertTrue(report["facts"]["links"]["classified"])
        self.assertEqual(report["summary"]["max_score"], 100)

    def test_bad_requests_return_structured_json_errors(self):
        status, _headers, raw = http_request("POST", self.base + "/api/analyze", "{}", headers={"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        self.assertEqual(json.loads(raw)["error"]["code"], "unsupported_media_type")

        status, _headers, raw = http_request("POST", self.base + "/api/analyze", b"{bad json", headers={"Content-Type": "application/json"})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["error"]["code"], "invalid_json")

        for payload, expected_status, expected_code in (
            ([], 400, "invalid_request"),
            ({"html": "<p>x</p>"}, 400, "invalid_mode"),
            ({"mode": "html", "html": "   "}, 422, "empty_html"),
            ({"mode": "html"}, 400, "invalid_html"),
            ({"mode": "html", "html": "<p>x</p>", "keywords": [f"k{i}" for i in range(13)]}, 400, "invalid_keywords"),
            ({"mode": "html", "html": "<p>x</p>", "keywords": ["x" * 61]}, 400, "invalid_keywords"),
            ({"mode": "html", "html": "<p>x</p>", "keywords": [1]}, 400, "invalid_keywords"),
            ({"mode": "url", "url": "file:///C:/Windows/win.ini"}, 400, "unsupported_scheme"),
            ({"mode": "url", "url": "http://127.0.0.1:9/"}, 403, "blocked_host"),
            ({"mode": "html", "html": "<p>x</p>", "base_url": "ftp://example.com/x"}, 400, "invalid_url"),
        ):
            with self.subTest(payload=payload):
                status, _headers, body, _raw = self.post(payload)
                self.assertEqual(status, expected_status)
                self.assertEqual(body["error"]["code"], expected_code)
                self.assertTrue(body["error"]["message"])

    def test_method_not_allowed_is_json(self):
        status, headers, raw = http_request("PUT", self.base + "/api/analyze", b"{}", headers={"Content-Type": "application/json"})
        self.assertEqual(status, 405)
        self.assertEqual(json.loads(raw)["error"]["code"], "method_not_allowed")
        self.assertEqual({k.lower(): v for k, v in headers.items()}["allow"], "GET, HEAD, POST")

    def test_request_and_raw_html_limits_are_enforced(self):
        with ranklens_server(max_request_bytes=1000, max_raw_html_bytes=120) as (_server, base):
            huge_request = {"mode": "html", "html": "x" * 2000}
            status, _headers, raw = http_request("POST", base + "/api/analyze", huge_request)
            self.assertEqual(status, 413)
            self.assertEqual(json.loads(raw)["error"]["code"], "request_too_large")
            over_raw_limit = {"mode": "html", "html": "x" * 500}
            status, _headers, raw = http_request("POST", base + "/api/analyze", over_raw_limit)
            self.assertEqual(status, 413)
            self.assertEqual(json.loads(raw)["error"]["code"], "html_too_large")
            status, _headers, raw = http_request("POST", base + "/api/analyze", {"mode": "demo"})
            self.assertEqual(status, 200)

    def test_browser_like_tabs_and_spaces_in_window_title_are_safe_in_json(self):
        keywords = "\u8fdb\u7a0b\u5ba1\u8ba1\t,\u8d28\u91cf\u590d\u76d8"
        status, _headers, report, raw = self.post({"mode": "demo", "keywords": keywords})
        self.assertEqual(status, 200)
        self.assertEqual([item["keyword"] for item in report["facts"]["keywords"]], ["进程审计", "质量复盘"])
        self.assertIn("进程审计", raw.decode("utf-8"))

    def test_url_mode_integration_with_local_fixture_server(self):
        with fixture_server() as fixture:
            with ranklens_server(
                allow_private_network_for_tests=True,
                fetch_timeout=2.0,
                max_fetch_bytes=200000,
                max_redirects=3,
            ) as (_server, base):
                def post_local(payload):
                    _status, _headers, _raw = http_request("POST", base + "/api/analyze", payload)
                    return _status, json.loads(_raw.decode("utf-8"))

                status, report = post_local(
                    {"mode": "url", "url": fixture.base_url + "/redirect/2", "keywords": ["流程审计"]}
                )
                self.assertEqual(status, 200)
                self.assertEqual(report["source"]["type"], "url")
                self.assertEqual(report["source"]["status"], 200)
                self.assertEqual(report["source"]["redirects"], 2)
                self.assertEqual(report["source"]["final_url"], fixture.base_url + "/page")
                self.assertIn("流程审计指南", report["source"]["label"])
                self.assertTrue(report["facts"]["links"]["classified"])
                self.assertEqual(report["summary"]["max_score"], 100)
                self.assertGreaterEqual(len(report["plan"]["tasks"]), 8)

                status, body = post_local({"mode": "url", "url": fixture.base_url + "/binary"})
                self.assertEqual(status, 422)
                self.assertEqual(body["error"]["code"], "unsupported_content_type")

                status, body = post_local({"mode": "url", "url": fixture.base_url + "/redirect/9"})
                self.assertEqual(status, 502)
                self.assertEqual(body["error"]["code"], "too_many_redirects")


if __name__ == "__main__":
    unittest.main()
