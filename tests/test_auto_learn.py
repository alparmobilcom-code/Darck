"""
DARCK NEURAL CORE — Automated Test Suite for Phase 07: Auto Learn
Covers scheduling, interruption, recovery, resource/network limits, topic approval,
duplicate detection, source quality, robots respect and live Flask APIs.
All network calls use deterministic mocks (zero live internet traffic).
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app import create_app
from auto_learn import (
    AutoLearnService,
    AutoLearnStorage,
    LearningConfig,
    LearningRun,
    ResearchTopic,
    evaluate_source,
    is_within_operating_hours,
    load_learning_config,
    save_learning_config,
)
from core import CoreConfig, EventBus, NeuralCoreEngine, StructuredLogger, TaskScheduler
from deep_reader import DeepReaderService, ReaderConfig
from knowledge_vault import KnowledgeVaultService, VaultConfig
from web_hunter import (
    HttpFetchResult,
    HunterConfig,
    HunterStorage,
    ProviderRegistry,
    SafeHttpClient,
    SearchProvider,
    SearchResult,
    WebHunterService,
)


class _StaticProvider(SearchProvider):
    """Deterministic public-source discovery provider for tests."""

    name = "custom_json"
    display_name = "Static Test Provider"
    description = "Returns a fixed list of public search results."

    def __init__(self, results: List[SearchResult]) -> None:
        self.results = results

    def is_configured(self) -> bool:
        return True

    def search(self, query: str, max_results: int, http_client: SafeHttpClient) -> List[SearchResult]:
        return self.results[:max_results]


def _mock_transport(routes: Dict[str, HttpFetchResult]):
    calls: List[str] = []

    def transport(url: str, _ua: str, _timeout: float, _max_bytes: int) -> HttpFetchResult:
        calls.append(url)
        return routes.get(
            url,
            HttpFetchResult(
                url=url, final_url=url, status=404, content_type="text/plain",
                body_text="not found", bytes_read=9, ok=False, error="HTTP 404: Not Found",
            ),
        )

    transport.calls = calls  # type: ignore[attr-defined]
    transport.routes = routes  # type: ignore[attr-defined]
    return transport


_ARTICLE_BODY = (
    "<html><head><title>SQLite FTS5 Reference</title></head><body>"
    "<h1>SQLite FTS5 Full-Text Search</h1>"
    "<p>SQLite FTS5 is a virtual table module that provides full-text search in 2026. "
    "It indexes 4 GB of documents with 512 MB of working memory efficiently.</p>"
    "<p>Query latency stayed below 120 ms across 1000 requests with 99% success rate. "
    "The documented benchmark covers 3 test corpora and 12 different tokenizers.</p>"
    "<p>Applications can combine BM25 ranking with prefix queries and column filters "
    "without running external services or additional daemons on the host.</p>"
    "</body></html>"
)


def _make_stack(
    tmp: str,
    results: Optional[List[SearchResult]] = None,
    routes: Optional[Dict[str, HttpFetchResult]] = None,
    clock: Optional[Any] = None,
    config_overrides: Optional[Dict[str, Any]] = None,
    scheduler: Optional[TaskScheduler] = None,
):
    base = Path(tmp)
    logger = StructuredLogger(log_path=base / "engine.jsonl", buffer_size=100)
    bus = EventBus(logger=logger)
    sched = scheduler or TaskScheduler(max_workers=1, event_bus=bus, logger=logger)
    if not sched.is_running:
        sched.start()

    hcfg = HunterConfig(
        base_dir=tmp, db_path="data/web_hunter.db",
        min_domain_interval_s=0.0, retry_backoff_s=0.0,
        active_provider="custom_json", respect_robots_txt=True,
    )
    if routes is None:
        routes = {
            "https://en.wikipedia.org/robots.txt": HttpFetchResult(
                url="https://en.wikipedia.org/robots.txt", final_url="https://en.wikipedia.org/robots.txt",
                status=200, content_type="text/plain", body_text="User-agent: *\nAllow: /\n",
                bytes_read=21, ok=True,
            ),
            "https://en.wikipedia.org/wiki/SQLite": HttpFetchResult(
                url="https://en.wikipedia.org/wiki/SQLite", final_url="https://en.wikipedia.org/wiki/SQLite",
                status=200, content_type="text/html", body_text=_ARTICLE_BODY,
                bytes_read=len(_ARTICLE_BODY), ok=True,
            ),
        }
    transport = _mock_transport(routes)
    hunter = WebHunterService(hcfg, transport=transport, event_bus=bus, logger=logger)
    providers = ProviderRegistry()
    providers.register(_StaticProvider(results if results is not None else [
        SearchResult(
            url="https://en.wikipedia.org/wiki/SQLite",
            title="SQLite FTS5 Reference",
            snippet="Public documentation about SQLite full-text search in 2026.",
            publication_date="2026-01-15",
            provider="custom_json",
        )
    ]))
    hunter.providers = providers

    reader = DeepReaderService(ReaderConfig(base_dir=tmp, vault_db_path="data/knowledge_vault.db"), event_bus=bus, logger=logger)
    vault = KnowledgeVaultService(VaultConfig(base_dir=tmp, db_path="data/knowledge_vault.db"), event_bus=bus, logger=logger)

    lcfg = LearningConfig(base_dir=tmp, db_path="data/auto_learn.db", config_file="config/auto_learn.json")
    lcfg.operating_hours_enabled = False
    if config_overrides:
        for k, v in config_overrides.items():
            setattr(lcfg, k, v)
    lcfg.validate()
    service = AutoLearnService(
        config=lcfg, hunter=hunter, reader=reader, vault=vault,
        event_bus=bus, logger=logger, scheduler=sched, clock=clock,
    )
    service.start()
    return {
        "service": service, "hunter": hunter, "reader": reader, "vault": vault,
        "transport": transport, "routes": routes, "scheduler": sched, "bus": bus, "logger": logger,
        "close": lambda: (service.close(), hunter.close(), reader.close(), vault.close(), sched.stop(), logger.close()),
    }


class TestConfigAndQuality(unittest.TestCase):
    def test_operating_hours_and_weekdays(self) -> None:
        cfg = LearningConfig(start_hour=22, end_hour=6, allowed_weekdays=[0, 1, 2, 3, 4])
        mon_23 = datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc)  # Monday
        tue_02 = datetime(2026, 12, 22, 2, 0, tzinfo=timezone.utc)
        tue_12 = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        sat_23 = datetime(2026, 12, 26, 23, 0, tzinfo=timezone.utc)
        self.assertTrue(is_within_operating_hours(cfg, mon_23)[0])
        self.assertTrue(is_within_operating_hours(cfg, tue_02)[0])
        self.assertFalse(is_within_operating_hours(cfg, tue_12)[0])
        self.assertFalse(is_within_operating_hours(cfg, sat_23)[0])

    def test_config_validation_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = LearningConfig(base_dir=tmp)
            cfg.validate()
            saved = save_learning_config(cfg)
            loaded = load_learning_config(base_dir=tmp)
            self.assertEqual(loaded.interval_minutes, 60)
            self.assertFalse(loaded.scheduling_enabled)
            bad = LearningConfig(base_dir=tmp, start_hour=30)
            with self.assertRaises(ValueError):
                bad.validate()
            bad2 = LearningConfig(base_dir=tmp, allowed_weekdays=[])
            with self.assertRaises(ValueError):
                bad2.validate()

    def test_quality_rejects_restrictions_and_code(self) -> None:
        base = dict(url="https://en.wikipedia.org/wiki/SQLite", title="SQLite", snippet="Public docs")
        self.assertTrue(evaluate_source(**base, verification_status="verified", body_text="x" * 700).accepted)
        self.assertFalse(evaluate_source(url="https://example.com/app.exe", title="Bin").accepted)
        self.assertFalse(evaluate_source(**base, verification_status="robots_disallowed").accepted)
        self.assertFalse(evaluate_source(**base, verification_status="access_restricted").accepted)
        self.assertFalse(evaluate_source(**base, http_status=403).accepted)
        self.assertFalse(evaluate_source(**base, content_type="application/octet-stream").accepted)
        self.assertFalse(evaluate_source(**base, notes="Paywall detected").accepted)
        self.assertFalse(evaluate_source(**base, min_quality_score=0.99).accepted)
        self.assertEqual(evaluate_source(url="file:///etc/passwd").grade, "rejected")


class TestSchedulingAndApproval(unittest.TestCase):
    def test_scheduling_pause_resume_and_topic_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stack = _make_stack(tmp, config_overrides={"scheduling_enabled": True, "interval_minutes": 5})
            try:
                svc = stack["service"]
                self.assertTrue(svc.scheduled)
                self.assertFalse(svc.paused)

                topic = svc.add_topic("SQLite FTS5", approved=False)
                self.assertFalse(topic.approved)
                blocked = svc.run_cycle(trigger="scheduled")
                self.assertEqual(blocked["status"], "skipped")
                self.assertFalse(stack["transport"].calls)

                with self.assertRaises(ValueError):
                    svc.approve_topic(topic.topic_id, "")
                approved = svc.approve_topic(topic.topic_id, "user:operator")
                self.assertTrue(approved.approved)
                self.assertEqual(approved.approved_by, "user:operator")

                # Due-topic gating: topic just added has no last_run_at, so it is due
                result = svc.run_cycle(trigger="scheduled")
                self.assertEqual(result["status"], "completed")
                self.assertEqual(result["totals"]["processed"], 1)
                self.assertGreaterEqual(result["totals"]["vault_items"], 1)
                self.assertEqual(svc.storage.stats()["total_learned_items"], 1)

                # Interval gating prevents immediate re-run of same topic
                skipped = svc.run_cycle(trigger="scheduled")
                self.assertEqual(skipped["status"], "skipped")

                pause = svc.pause()
                self.assertTrue(pause["paused"])
                self.assertFalse(svc.scheduled)
                paused_run = svc.run_cycle(trigger="manual", topic_id=topic.topic_id)
                self.assertEqual(paused_run["status"], "blocked")
                self.assertEqual(paused_run["run"]["message"], "paused")

                resume = svc.resume()
                self.assertFalse(resume["paused"])
                self.assertTrue(svc.scheduled)
                self.assertEqual(svc.status()["model_retraining"], False)
            finally:
                stack["close"]()

    def test_unapproved_adhoc_query_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stack = _make_stack(tmp)
            try:
                svc = stack["service"]
                res = svc.run_cycle(query="SQLite FTS5", approved_by="")
                self.assertEqual(res["status"], "blocked")
                self.assertEqual(stack["transport"].calls, [])
                res2 = svc.run_cycle(query="SQLite FTS5", approved_by="user:alice")
                self.assertEqual(res2["status"], "completed")
            finally:
                stack["close"]()


class TestInterruptionAndRecovery(unittest.TestCase):
    def test_interrupt_stops_in_flight_cycle(self) -> None:
        pages = [
            SearchResult(url=f"https://en.wikipedia.org/wiki/Page{i}", title=f"Page {i}", snippet="Public info", provider="custom_json")
            for i in range(4)
        ]
        routes = {
            "https://en.wikipedia.org/robots.txt": HttpFetchResult(
                url="https://en.wikipedia.org/robots.txt", final_url="https://en.wikipedia.org/robots.txt",
                status=200, content_type="text/plain", body_text="User-agent: *\nAllow: /\n", bytes_read=21, ok=True,
            )
        }
        for i in range(4):
            routes[f"https://en.wikipedia.org/wiki/Page{i}"] = HttpFetchResult(
                url=f"https://en.wikipedia.org/wiki/Page{i}", final_url=f"https://en.wikipedia.org/wiki/Page{i}",
                status=200, content_type="text/html", body_text=_ARTICLE_BODY.replace("SQLite FTS5", f"Page {i}") + f" Unique marker {i}.",
                bytes_read=len(_ARTICLE_BODY), ok=True,
            )

        with tempfile.TemporaryDirectory() as tmp:
            stack = _make_stack(tmp, results=pages, routes=routes, config_overrides={"max_requests_per_run": 20})
            try:
                svc = stack["service"]
                topic = svc.add_topic("many pages", approved=True, approved_by="tester", max_results=4)
                original = stack["transport"]

                # Wrap the mock transport to trigger interruption after the first document fetch
                # (robots.txt + 1 article = 2 calls)
                def interrupting_transport(url, ua, timeout, max_bytes):
                    res = original(url, ua, timeout, max_bytes)
                    if len(original.calls) >= 2:
                        svc.interrupt()
                    return res

                stack["hunter"].http_client._transport = interrupting_transport
                result = svc.run_cycle(topic_id=topic.topic_id)
                self.assertEqual(result["status"], "interrupted")
                self.assertEqual(result["totals"]["processed"], 1)
                self.assertLess(result["totals"]["discovered"], 4)
            finally:
                stack["close"]()

    def test_recovery_marks_stale_running_runs_and_restores_pause(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stack = _make_stack(tmp, config_overrides={"scheduling_enabled": True})
            try:
                svc = stack["service"]
                stale = svc.storage.add_run(
                    LearningRun(topic_id=None, query="stale cycle", trigger="scheduled", status="running")
                )
                svc.pause("operator pause before restart")
                svc.close()

                # Simulate a fresh service instance against the same SQLite DB
                fresh = AutoLearnService(config=svc.config, scheduler=stack["scheduler"])
                try:
                    self.assertTrue(fresh.paused)
                    resumed = fresh.start()
                    self.assertEqual(resumed["recovered_runs"], 1)
                    self.assertFalse(fresh.scheduled)
                    self.assertEqual(fresh.storage.get_run(stale.run_id).status, "interrupted")
                    self.assertIn("Recovered", fresh.storage.get_run(stale.run_id).message)
                finally:
                    fresh.close()
            finally:
                stack["close"]()

    def test_recovery_reschedules_after_unpaused_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stack = _make_stack(tmp, config_overrides={"scheduling_enabled": True})
            try:
                svc = stack["service"]
                self.assertTrue(svc.scheduled)
                svc.stop()
                fresh = AutoLearnService(config=svc.config, scheduler=stack["scheduler"],
                                         hunter=stack["hunter"], reader=stack["reader"], vault=stack["vault"])
                try:
                    fresh.start()
                    self.assertTrue(fresh.scheduled)
                finally:
                    fresh.close()
            finally:
                stack["close"]()


class TestResourceLimitsAndDuplicates(unittest.TestCase):
    def test_daily_request_byte_document_and_run_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stack = _make_stack(tmp, config_overrides={
                "max_runs_per_day": 1,
                "max_requests_per_day": 3,
                "max_requests_per_run": 3,
                "max_docs_per_day": 1,
                "max_bytes_per_day": 60000,
            })
            try:
                svc = stack["service"]
                topic = svc.add_topic("SQLite", approved=True, approved_by="tester")
                res = svc.run_cycle(topic_id=topic.topic_id)
                self.assertEqual(res["status"], "completed")
                usage = svc.storage.get_daily_usage()
                self.assertEqual(usage.documents, 1)
                self.assertLessEqual(usage.requests, 3)
                self.assertLessEqual(usage.bytes_downloaded, 60000)

                # Daily run cap stops the next cycle before any network activity
                calls_before = len(stack["transport"].calls)
                second = svc.run_cycle(topic_id=topic.topic_id)
                self.assertEqual(second["status"], "blocked")
                self.assertIn("daily_run_limit_reached", second["run"]["message"])
                self.assertEqual(len(stack["transport"].calls), calls_before)
            finally:
                stack["close"]()

    def test_byte_limit_blocks_oversized_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stack = _make_stack(tmp, config_overrides={
                "max_runs_per_day": 5,
                "max_requests_per_day": 50,
                "max_requests_per_run": 20,
                "max_bytes_per_day": 100,
                "max_bytes_per_run": 100,
            })
            try:
                svc = stack["service"]
                topic = svc.add_topic("SQLite", approved=True, approved_by="tester")
                res = svc.run_cycle(topic_id=topic.topic_id)
                self.assertEqual(res["status"], "limited")
                self.assertEqual(res["totals"]["processed"], 0)
                self.assertGreater(svc.storage.get_daily_usage().bytes_downloaded, 100)
            finally:
                stack["close"]()

    def test_url_and_content_duplicate_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stack = _make_stack(tmp, config_overrides={"max_runs_per_day": 5, "max_requests_per_run": 20})
            try:
                svc = stack["service"]
                topic = svc.add_topic("SQLite", approved=True, approved_by="tester")
                first = svc.run_cycle(topic_id=topic.topic_id)
                self.assertEqual(first["status"], "completed")
                self.assertEqual(first["totals"]["processed"], 1)

                # Same canonical URL is a duplicate at Auto Learn layer
                second = svc.run_cycle(topic_id=topic.topic_id)
                self.assertEqual(second["status"], "completed")
                self.assertEqual(second["totals"]["duplicates"], 1)
                self.assertEqual(second["totals"]["processed"], 0)
                self.assertEqual(svc.storage.stats()["total_learned_items"], 1)

                # Same content under a different URL is caught by SHA-256 / Deep Reader dedup
                svc.storage._conn.execute("DELETE FROM learned_items")
                svc.storage._conn.commit()
                stack["hunter"].storage._conn.execute("DELETE FROM discovered_sources")
                stack["hunter"].storage._conn.commit()
                stack["hunter"].providers.register(_StaticProvider([
                    SearchResult(url="https://en.wikipedia.org/wiki/SQLite_Mirror", title="Mirror",
                                 snippet="Mirror", publication_date="2026-01-15", provider="custom_json")
                ]))
                stack["routes"]["https://en.wikipedia.org/wiki/SQLite_Mirror"] = HttpFetchResult(
                    url="https://en.wikipedia.org/wiki/SQLite_Mirror",
                    final_url="https://en.wikipedia.org/wiki/SQLite_Mirror",
                    status=200, content_type="text/html", body_text=_ARTICLE_BODY,
                    bytes_read=len(_ARTICLE_BODY), ok=True,
                )
                third = svc.run_cycle(topic_id=topic.topic_id)
                self.assertEqual(third["status"], "completed")
                self.assertEqual(third["totals"]["duplicates"], 1)
                self.assertEqual(third["totals"]["processed"], 0)
            finally:
                stack["close"]()

    def test_robots_and_access_restrictions_never_bypassed(self) -> None:
        results = [
            SearchResult(url="https://blocked.example.org/private", title="Private", snippet="Disallowed", provider="custom_json"),
            SearchResult(url="https://restricted.example.org/paywall", title="Paywall", snippet="Subscribers only", provider="custom_json"),
        ]
        routes = {
            "https://blocked.example.org/robots.txt": HttpFetchResult(
                url="https://blocked.example.org/robots.txt", final_url="https://blocked.example.org/robots.txt",
                status=200, content_type="text/plain", body_text="User-agent: *\nDisallow: /\n", bytes_read=24, ok=True,
            ),
            "https://restricted.example.org/robots.txt": HttpFetchResult(
                url="https://restricted.example.org/robots.txt", final_url="https://restricted.example.org/robots.txt",
                status=200, content_type="text/plain", body_text="User-agent: *\nAllow: /\n", bytes_read=21, ok=True,
            ),
            "https://restricted.example.org/paywall": HttpFetchResult(
                url="https://restricted.example.org/paywall", final_url="https://restricted.example.org/paywall",
                status=403, content_type="text/html", body_text="Forbidden", bytes_read=9,
                ok=False, access_restricted=True, error="HTTP 403: Forbidden",
            ),
        }
        with tempfile.TemporaryDirectory() as tmp:
            stack = _make_stack(tmp, results=results, routes=routes)
            try:
                svc = stack["service"]
                topic = svc.add_topic("restricted sources", approved=True, approved_by="tester")
                res = svc.run_cycle(topic_id=topic.topic_id)
                self.assertEqual(res["status"], "completed")
                self.assertEqual(res["totals"]["processed"], 0)
                self.assertEqual(res["totals"]["blocked"], 2)
                self.assertNotIn("https://blocked.example.org/private", stack["transport"].calls)
            finally:
                stack["close"]()


class TestFlaskApi(unittest.TestCase):
    def test_live_dashboard_and_api_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = CoreConfig(base_dir=tmp, log_file=str(Path(tmp) / "engine.jsonl"), health_check_interval_s=30.0)
            engine = NeuralCoreEngine(config=cfg)
            client = create_app(engine=engine, auto_start=True).test_client()
            try:
                html = client.get("/auto-learn").get_data(as_text=True)
                self.assertEqual(client.get("/auto-learn").status_code, 200)
                self.assertNotIn("illustrative placeholders only", html)
                self.assertIn("Controlled Public-Source Research", html)

                status = client.get("/api/auto-learn/status").get_json()
                self.assertEqual(status["phase"], "07")
                self.assertFalse(status["model_retraining"])
                self.assertFalse(status["scheduling_enabled"])

                t = client.post("/api/auto-learn/topics", json={"query": "Python docs", "approved": False})
                self.assertEqual(t.status_code, 201)
                tid = t.get_json()["topic"]["topic_id"]

                run = client.post("/api/auto-learn/run", json={"topic_id": tid})
                self.assertEqual(run.status_code, 200)
                self.assertEqual(run.get_json()["status"], "blocked")

                appr = client.post(f"/api/auto-learn/topics/{tid}/approve", json={"approved_by": "user:op"})
                self.assertTrue(appr.get_json()["ok"])
                self.assertEqual(client.post("/api/auto-learn/pause", json={}).get_json()["paused"], True)
                self.assertEqual(client.get("/api/auto-learn/status").get_json()["paused"], True)
                self.assertEqual(client.post("/api/auto-learn/resume", json={}).get_json()["paused"], False)

                cfg_res = client.post("/api/auto-learn/config", json={"interval_minutes": 45, "max_docs_per_day": 4})
                self.assertEqual(cfg_res.status_code, 200)
                self.assertEqual(cfg_res.get_json()["config"]["interval_minutes"], 45)
                self.assertEqual(client.post("/api/auto-learn/config", json={"start_hour": 99}).status_code, 400)

                self.assertEqual(client.get("/api/auto-learn/topics").status_code, 200)
                self.assertEqual(client.get("/api/auto-learn/history").status_code, 200)
                self.assertEqual(client.get("/api/auto-learn/items").status_code, 200)
                self.assertEqual(client.delete(f"/api/auto-learn/topics/{tid}").status_code, 200)
                self.assertEqual(client.delete(f"/api/auto-learn/topics/{tid}").status_code, 404)
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main()
