"""
DARCK NEURAL CORE — Automated Test Suite for Phase 03: Web Hunter
All network and search provider interactions use deterministic mocks (zero live internet calls).
"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from typing import Dict

from app import create_app
from core import CoreConfig, EventBus, NeuralCoreEngine, StructuredLogger
from web_hunter import (
    CustomJSONProvider,
    DomainFilter,
    DuckDuckGoInstantProvider,
    HttpFetchResult,
    HunterConfig,
    ProviderRegistry,
    RobotsPolicyCache,
    SafeHttpClient,
    SearXNGProvider,
    VerificationStatus,
    WebHunterService,
    WikipediaSearchProvider,
    canonicalize_url,
    extract_metadata,
    validate_url,
)


def _mock_transport(routes: Dict[str, HttpFetchResult | list[HttpFetchResult]]):
    """Build a deterministic fake transport returning pre-canned responses."""
    calls: list[str] = []
    counters: Dict[str, int] = {}

    def transport(url: str, _ua: str, _timeout: float, _max_bytes: int) -> HttpFetchResult:
        calls.append(url)
        item = routes.get(url)
        if isinstance(item, list):
            idx = counters.get(url, 0)
            counters[url] = idx + 1
            return item[min(idx, len(item) - 1)]
        if isinstance(item, HttpFetchResult):
            return item
        return HttpFetchResult(
            url=url,
            final_url=url,
            status=404,
            content_type="text/plain",
            body_text="not found",
            bytes_read=9,
            ok=False,
            error="HTTP 404: Not Found",
        )

    transport.calls = calls  # type: ignore[attr-defined]
    return transport


class TestSecurityAndFiltering(unittest.TestCase):
    def test_url_validation_blocks_unsafe_targets(self) -> None:
        bad_urls = [
            "",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "ftp://example.com/file",
            "https://user:pass@example.com/",
            "http://localhost/admin",
            "http://127.0.0.1:5000/api/engine/status",
            "http://192.168.1.10/",
            "http://10.0.0.1/",
            "http://169.254.169.254/latest/meta-data/",
            "https://example.com/a\r\nb",
            "https://intranet/",
        ]
        for url in bad_urls:
            res = validate_url(url)
            self.assertFalse(res.valid, f"Expected URL to be blocked: {url}")

        good = validate_url("https://Example.ORG:443/Docs/Page/?b=2&utm_source=x&a=1#top")
        self.assertTrue(good.valid)
        self.assertEqual(good.domain, "example.org")
        self.assertEqual(good.canonical_url, "https://example.org/Docs/Page?a=1&b=2")

    def test_canonicalization_dedup_equivalence(self) -> None:
        u1 = canonicalize_url("https://example.org/article/?utm_source=news&id=7#section")
        u2 = canonicalize_url("HTTPS://EXAMPLE.ORG:443/article?id=7")
        self.assertEqual(u1, u2)

    def test_domain_filter_allow_and_block(self) -> None:
        f = DomainFilter(allowed_domains=["python.org", "wikipedia.org"], blocked_domains=["private.python.org"])
        self.assertTrue(f.is_allowed("docs.python.org")[0])
        self.assertTrue(f.is_allowed("en.wikipedia.org")[0])
        self.assertFalse(f.is_allowed("private.python.org")[0])
        self.assertFalse(f.is_allowed("example.com")[0])


class TestMetadataExtractorAndRobots(unittest.TestCase):
    def test_safe_metadata_extraction_ignores_scripts_and_detects_paywall(self) -> None:
        html = """
        <html>
          <head>
            <title>Safe Research Paper<script>alert('xss')</script></title>
            <meta property="article:published_time" content="2026-10-12T08:30:00Z">
            <meta name="robots" content="noindex">
          </head>
          <body>
            <script>var malicious = "do not execute";</script>
            <p>Public abstract text.</p>
          </body>
        </html>
        """
        meta = extract_metadata(html)
        self.assertEqual(meta.title, "Safe Research Paper")
        self.assertNotIn("alert", meta.title)
        self.assertEqual(meta.publication_date, "2026-10-12T08:30:00Z")
        self.assertTrue(meta.noindex_or_noarchive)
        self.assertFalse(meta.paywall_detected)

        ld_html = """
        <html><head><title>News Item</title>
        <script type="application/ld+json">{"datePublished":"2026-09-01","isAccessibleForFree":false}</script>
        </head><body></body></html>
        """
        ld_meta = extract_metadata(ld_html)
        self.assertEqual(ld_meta.publication_date, "2026-09-01")
        self.assertTrue(ld_meta.paywall_detected)

    def test_robots_cache_respects_disallow_and_delay(self) -> None:
        def fetcher(url: str):
            if url == "https://public.example.org/robots.txt":
                return 200, "User-agent: *\nDisallow: /private/\nCrawl-delay: 2\n"
            if url == "https://locked.example.org/robots.txt":
                return 403, ""
            return 404, ""

        cache = RobotsPolicyCache(user_agent="DarckBot/1.0", fetcher=fetcher)
        r_ok = cache.check("https://public.example.org/articles/intro")
        self.assertTrue(r_ok.allowed)
        self.assertEqual(r_ok.crawl_delay_s, 2.0)

        r_deny = cache.check("https://public.example.org/private/data")
        self.assertFalse(r_deny.allowed)

        r_403 = cache.check("https://locked.example.org/anything")
        self.assertFalse(r_403.allowed)


class TestHttpClientAndProviders(unittest.TestCase):
    def test_retry_transient_503_no_retry_403_and_block_ssrf_redirect(self) -> None:
        routes = {
            "https://flaky.example.org/doc": [
                HttpFetchResult("https://flaky.example.org/doc", "https://flaky.example.org/doc", 503, "", "", 0, False, error="HTTP 503"),
                HttpFetchResult("https://flaky.example.org/doc", "https://flaky.example.org/doc", 200, "text/html", "<title>Recovered</title>", 24, True),
            ],
            "https://auth.example.org/secret": [
                HttpFetchResult("https://auth.example.org/secret", "https://auth.example.org/secret", 403, "", "", 0, False, access_restricted=True, error="HTTP 403"),
            ],
            "https://redir.example.org/go": HttpFetchResult(
                "https://redir.example.org/go", "https://redir.example.org/go", 302, "", "", 0, False, error="REDIRECT:http://127.0.0.1:5000/internal"
            ),
        }
        transport = _mock_transport(routes)
        client = SafeHttpClient(
            user_agent="TestBot/1.0",
            max_retries=2,
            retry_backoff_s=0.01,
            min_domain_interval_s=0.0,
            transport=transport,
        )

        res_ok = client.fetch("https://flaky.example.org/doc")
        self.assertTrue(res_ok.ok)
        self.assertEqual(res_ok.attempts, 2)

        res_403 = client.fetch("https://auth.example.org/secret")
        self.assertFalse(res_403.ok)
        self.assertTrue(res_403.access_restricted)
        self.assertEqual(res_403.attempts, 1)

        res_ssrf = client.fetch("https://redir.example.org/go")
        self.assertFalse(res_ssrf.ok)
        self.assertIn("Blocked unsafe URL", res_ssrf.error or "")

    def test_domain_rate_limiter_enforces_spacing(self) -> None:
        transport = _mock_transport(
            {
                "https://slow.example.org/p1": HttpFetchResult("https://slow.example.org/p1", "https://slow.example.org/p1", 200, "text/plain", "a", 1, True),
                "https://slow.example.org/p2": HttpFetchResult("https://slow.example.org/p2", "https://slow.example.org/p2", 200, "text/plain", "b", 1, True),
            }
        )
        client = SafeHttpClient(user_agent="TestBot", min_domain_interval_s=0.08, transport=transport)
        t0 = time.monotonic()
        client.fetch("https://slow.example.org/p1")
        client.fetch("https://slow.example.org/p2")
        self.assertGreaterEqual(time.monotonic() - t0, 0.07)

    def test_search_provider_adapters_parse_mock_json(self) -> None:
        wiki_payload = json.dumps({
            "query": {"search": [{"title": "Flask (web framework)", "snippet": "<b>Flask</b> is a micro framework", "timestamp": "2026-08-14T12:00:00Z"}]}
        })
        ddg_payload = json.dumps({
            "Heading": "Python",
            "AbstractURL": "https://en.wikipedia.org/wiki/Python_(programming_language)",
            "AbstractText": "High-level programming language.",
            "RelatedTopics": [{"FirstURL": "https://docs.python.org/3/", "Text": "Python Docs - Official docs"}],
        })
        searx_payload = json.dumps({
            "results": [{"url": "https://python.org/about", "title": "About Python", "content": "Info", "publishedDate": "2026-05-01"}]
        })
        custom_payload = json.dumps({
            "results": [{"url": "https://example.org/guide", "title": "Guide", "snippet": "Open guide", "published_date": "2026-06-02"}]
        })

        def multi_transport(url: str, _ua: str, _t: float, _m: int) -> HttpFetchResult:
            if "wikipedia.org" in url:
                return HttpFetchResult(url, url, 200, "application/json", wiki_payload, len(wiki_payload), True)
            if "duckduckgo.com" in url:
                return HttpFetchResult(url, url, 200, "application/json", ddg_payload, len(ddg_payload), True)
            if "searx.example.org" in url:
                return HttpFetchResult(url, url, 200, "application/json", searx_payload, len(searx_payload), True)
            return HttpFetchResult(url, url, 200, "application/json", custom_payload, len(custom_payload), True)

        client = SafeHttpClient(user_agent="TestBot", min_domain_interval_s=0.0, transport=multi_transport)

        w_res = WikipediaSearchProvider().search("Flask", 5, client)
        self.assertEqual(len(w_res), 1)
        self.assertEqual(w_res[0].snippet, "Flask is a micro framework")

        d_res = DuckDuckGoInstantProvider().search("Python", 5, client)
        self.assertEqual(len(d_res), 2)

        s_res = SearXNGProvider("https://searx.example.org").search("Python", 5, client)
        self.assertEqual(s_res[0].url, "https://python.org/about")

        c_res = CustomJSONProvider("https://custom.example.org/search").search("Guide", 5, client)
        self.assertEqual(c_res[0].publication_date, "2026-06-02")


class TestWebHunterServiceAndFlaskAPI(unittest.TestCase):
    def _build_mocked_service(self, tmp: str) -> WebHunterService:
        cfg = HunterConfig(
            base_dir=tmp,
            db_path=str(Path(tmp) / "hunter.db"),
            config_file=str(Path(tmp) / "web_hunter.json"),
            active_provider="wikipedia",
            min_domain_interval_s=0.0,
            retry_backoff_s=0.01,
            blocked_domains=["blocked.example.org"],
        )
        wiki_json = json.dumps({
            "query": {
                "search": [
                    {"title": "Open Article", "snippet": "Public article", "timestamp": "2026-01-10T00:00:00Z"},
                    {"title": "Open Article", "snippet": "Duplicate entry", "timestamp": "2026-01-10T00:00:00Z"},
                ]
            }
        })
        custom_json = json.dumps({
            "results": [
                {"url": "https://public.example.org/ok", "title": "Fallback", "snippet": "Verified source"},
                {"url": "https://public.example.org/private/secret", "title": "Secret", "snippet": "Disallowed by robots"},
                {"url": "https://blocked.example.org/spam", "title": "Blocked", "snippet": "Blocked domain"},
                {"url": "https://paywall.example.org/story", "title": "Paid Story", "snippet": "Restricted"},
                {"url": "http://127.0.0.1/local", "title": "Local SSRF", "snippet": "Invalid URL"},
            ]
        })

        routes = {
            "https://public.example.org/robots.txt": HttpFetchResult(
                "https://public.example.org/robots.txt", "https://public.example.org/robots.txt",
                200, "text/plain", "User-agent: *\nDisallow: /private/\n", 40, True,
            ),
            "https://public.example.org/ok": HttpFetchResult(
                "https://public.example.org/ok", "https://public.example.org/ok",
                200, "text/html",
                '<html><head><title>Real Public Page</title><meta property="article:published_time" content="2026-11-20"></head><body>Hello</body></html>',
                120, True,
            ),
            "https://paywall.example.org/robots.txt": HttpFetchResult(
                "https://paywall.example.org/robots.txt", "https://paywall.example.org/robots.txt",
                404, "text/plain", "", 0, False,
            ),
            "https://paywall.example.org/story": HttpFetchResult(
                "https://paywall.example.org/story", "https://paywall.example.org/story",
                402, "text/html", "", 0, False, access_restricted=True, error="HTTP 402: Payment Required",
            ),
        }

        base_transport = _mock_transport(routes)

        def smart_transport(url: str, ua: str, timeout: float, max_b: int) -> HttpFetchResult:
            if "en.wikipedia.org/w/api.php" in url:
                return HttpFetchResult(url, url, 200, "application/json", wiki_json, len(wiki_json), True)
            if "custom.example.org/search" in url:
                return HttpFetchResult(url, url, 200, "application/json", custom_json, len(custom_json), True)
            if "en.wikipedia.org/wiki/Open_Article" in url:
                return HttpFetchResult(url, url, 200, "text/html", "<title>Open Article — Wiki</title>", 34, True)
            return base_transport(url, ua, timeout, max_b)

        providers = ProviderRegistry()
        providers.register(WikipediaSearchProvider())
        providers.register(CustomJSONProvider("https://custom.example.org/search"))
        logger = StructuredLogger(Path(tmp) / "hunter.jsonl", level="DEBUG")
        bus = EventBus(logger=logger)
        return WebHunterService(
            config=cfg,
            providers=providers,
            transport=smart_transport,
            event_bus=bus,
            logger=logger,
        )

    def test_full_discovery_metadata_dedup_robots_and_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._build_mocked_service(tmp)
            try:
                res = svc.run_search("test topic", provider_name="custom_json", max_results=10)
                hist = res["history"]
                self.assertEqual(hist["results_found"], 5)
                self.assertEqual(hist["sources_saved"], 1)
                self.assertEqual(hist["blocked_or_filtered"], 4)

                # Verify all 7 required metadata fields exist on the verified source
                verified = svc.storage.list_sources(status=VerificationStatus.VERIFIED.value)
                self.assertEqual(len(verified), 1)
                v = verified[0]
                self.assertEqual(v.url, "https://public.example.org/ok")
                self.assertEqual(v.title, "Real Public Page")
                self.assertEqual(v.domain, "public.example.org")
                self.assertTrue(bool(v.retrieval_date))
                self.assertEqual(v.publication_date, "2026-11-20")
                self.assertEqual(v.content_type, "text/html")
                self.assertEqual(v.verification_status, "verified")

                # Re-running detects duplicates cleanly
                res2 = svc.run_search("test topic", provider_name="custom_json", max_results=10)
                self.assertGreaterEqual(res2["history"]["duplicates_skipped"], 3)

                # Specific honest statuses stored
                self.assertEqual(len(svc.storage.list_sources(status="robots_disallowed")), 1)
                self.assertEqual(len(svc.storage.list_sources(status="domain_filtered")), 1)
                self.assertEqual(len(svc.storage.list_sources(status="access_restricted")), 1)
            finally:
                svc.logger.close()
                svc.close()

    def test_flask_web_hunter_api_integration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hunter_svc = self._build_mocked_service(tmp)
            cfg = CoreConfig(
                base_dir=tmp,
                log_file=str(Path(tmp) / "core.jsonl"),
                health_check_interval_s=30.0,
            )
            engine = NeuralCoreEngine(config=cfg)
            # Swap in mocked service so Flask API test stays 100% offline
            engine.web_hunter_module._service = hunter_svc
            engine.web_hunter_module._owns_service = False
            flask_app = create_app(engine=engine, auto_start=True)
            client = flask_app.test_client()
            try:
                self.assertEqual(client.get("/web-hunter").status_code, 200)
                self.assertEqual(client.get("/api/hunter/status").status_code, 200)

                # Save & delete query
                add_q = client.post("/api/hunter/queries", json={"query": "Flask security", "provider": "wikipedia"})
                self.assertEqual(add_q.status_code, 201)
                qid = add_q.get_json()["query"]["query_id"]

                # Execute mocked search through API
                sr = client.post("/api/hunter/search", json={"query": "Open Article", "provider": "wikipedia", "max_results": 3})
                self.assertEqual(sr.status_code, 200)
                self.assertEqual(sr.get_json()["history"]["duplicates_skipped"], 1)

                sources_resp = client.get("/api/hunter/sources?status=verified")
                self.assertEqual(sources_resp.status_code, 200)
                self.assertEqual(len(sources_resp.get_json()["items"]), 1)

                self.assertEqual(client.get("/api/hunter/history").status_code, 200)
                self.assertEqual(client.delete(f"/api/hunter/queries/{qid}").status_code, 200)

                # Update domain policy
                cfg_resp = client.post("/api/hunter/config", json={"blocked_domains": "spam.example.org"})
                self.assertEqual(cfg_resp.status_code, 200)
                self.assertIn("spam.example.org", cfg_resp.get_json()["config"]["blocked_domains"])
            finally:
                engine.shutdown()
                hunter_svc.logger.close()
                hunter_svc.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
