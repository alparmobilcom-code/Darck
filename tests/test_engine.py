"""
DARCK NEURAL CORE — Automated Test Suite (Phase 02)
Tests configuration, structured logging, event bus, module registry & recovery,
task scheduler, real health monitoring, NeuralCoreEngine orchestration, and Flask APIs.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from core import (
    BaseModule,
    CoreConfig,
    EngineState,
    EventBus,
    HealthMonitor,
    ModuleDescriptor,
    ModuleHealth,
    ModuleState,
    NeuralCoreEngine,
    StructuredLogger,
    TaskScheduler,
    load_config,
    save_config,
)


class _FlakyModule(BaseModule):
    """Test helper module that fails N times on start before recovering."""

    def __init__(self, name: str, fail_starts: int = 1, dependencies: tuple[str, ...] = ()) -> None:
        super().__init__(
            ModuleDescriptor(
                name=name,
                display_name=f"Flaky {name}",
                category="test",
                description="Test module simulating transient failure.",
                dependencies=dependencies,
            )
        )
        self.fail_starts = fail_starts
        self.start_calls = 0
        self.stop_calls = 0
        self.running = False
        self.healthy = True

    def start(self) -> None:
        self.start_calls += 1
        if self.start_calls <= self.fail_starts:
            raise RuntimeError(f"Transient start failure #{self.start_calls}")
        self.running = True

    def stop(self) -> None:
        self.stop_calls += 1
        self.running = False

    def health_check(self) -> ModuleHealth:
        return ModuleHealth(healthy=self.running and self.healthy, message="ok" if self.healthy else "unhealthy")


class _SimpleModule(BaseModule):
    def __init__(self, name: str, dependencies: tuple[str, ...] = (), events_log: list[str] | None = None) -> None:
        super().__init__(
            ModuleDescriptor(
                name=name,
                display_name=name,
                category="test",
                description="Ordered lifecycle test module.",
                dependencies=dependencies,
            )
        )
        self._log = events_log
        self.active = False

    def start(self) -> None:
        self.active = True
        if self._log is not None:
            self._log.append(f"start:{self.descriptor.name}")

    def stop(self) -> None:
        self.active = False
        if self._log is not None:
            self._log.append(f"stop:{self.descriptor.name}")


class TestConfig(unittest.TestCase):
    def test_save_load_and_env_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "engine.json"
            cfg = CoreConfig(base_dir=tmp, max_workers=3, log_level="debug", port=5055)
            save_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())

            loaded = load_config(config_path=cfg_path, base_dir=tmp, apply_env=False)
            self.assertEqual(loaded.max_workers, 3)
            self.assertEqual(loaded.log_level, "DEBUG")
            self.assertEqual(loaded.port, 5055)

            with patch.dict(os.environ, {"DNC_MAX_WORKERS": "2", "DNC_DISABLED_MODULES": "health_monitor"}):
                env_loaded = load_config(config_path=cfg_path, base_dir=tmp, apply_env=True)
                self.assertEqual(env_loaded.max_workers, 2)
                self.assertEqual(env_loaded.disabled_modules, ["health_monitor"])

    def test_validation_rejects_invalid_values(self) -> None:
        with self.assertRaises(ValueError):
            CoreConfig(max_workers=0).validate()
        with self.assertRaises(ValueError):
            CoreConfig(log_level="INVALID").validate()
        with self.assertRaises(ValueError):
            CoreConfig(port=70000).validate()


class TestStructuredLogger(unittest.TestCase):
    def test_jsonl_output_and_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "test.jsonl"
            logger = StructuredLogger(log_path=log_path, level="DEBUG", buffer_size=50)
            try:
                logger.info("core.test", "Engine ready", workers=2)
                logger.warning("core.mem", "Memory near threshold")
                try:
                    raise ZeroDivisionError("boom")
                except ZeroDivisionError as exc:
                    logger.error("core.math", "Division failed", error=exc)

                self.assertEqual(len(logger.query(level="ERROR")), 1)
                self.assertEqual(logger.query(level="ERROR")[0]["error_type"], "ZeroDivisionError")
                self.assertEqual(len(logger.query(search="threshold")), 1)
                self.assertEqual(len(logger.query(source="core.test")), 1)
            finally:
                logger.close()

            lines = log_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 3)
            parsed = json.loads(lines[-1])
            self.assertEqual(parsed["level"], "ERROR")
            self.assertIn("traceback", parsed)


class TestEventBus(unittest.TestCase):
    def test_pubsub_wildcards_unsubscribe_and_error_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            logger = StructuredLogger(Path(tmp) / "bus.jsonl", level="DEBUG")
            bus = EventBus(history_size=20, logger=logger)
            received: list[str] = []

            def bad_handler(_evt):
                raise RuntimeError("subscriber crash")

            sub_all = bus.subscribe("module.*", lambda evt: received.append(f"wild:{evt.topic}"))
            sub_exact = bus.subscribe("module.started", lambda evt: received.append(f"exact:{evt.payload['name']}"))
            bus.subscribe("module.*", bad_handler)

            bus.publish("module.started", {"name": "alpha"}, source="test")
            self.assertIn("wild:module.started", received)
            self.assertIn("exact:alpha", received)
            self.assertEqual(bus.stats()["handler_errors"], 1)

            self.assertTrue(bus.unsubscribe(sub_all))
            self.assertTrue(bus.unsubscribe(sub_exact))
            self.assertFalse(bus.unsubscribe("does-not-exist"))

            bus.publish("other.event", {}, source="test")
            recent = bus.recent_events(topic_filter="module.*", limit=10)
            self.assertEqual(len(recent), 1)
            logger.close()


class TestTaskScheduler(unittest.TestCase):
    def test_oneshot_interval_cancel_and_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            logger = StructuredLogger(Path(tmp) / "sched.jsonl", level="DEBUG")
            bus = EventBus(logger=logger)
            sched = TaskScheduler(max_workers=2, max_history=50, event_bus=bus, logger=logger)
            sched.start()
            try:
                done = threading.Event()
                results: list[str] = []

                sched.submit("fast_job", lambda: (results.append("ok"), done.set()))
                self.assertTrue(done.wait(timeout=2.0))

                # Interval task runs multiple times and can be cancelled
                ticks = []
                tick_event = threading.Event()

                def tick():
                    ticks.append(time.monotonic())
                    if len(ticks) >= 2:
                        tick_event.set()

                interval_id = sched.schedule_interval("ticker", tick, interval_s=0.06, run_immediately=True)
                self.assertTrue(tick_event.wait(timeout=2.0))
                self.assertTrue(sched.cancel(interval_id))

                # Failing task is isolated and recorded cleanly
                fail_id = sched.submit("failing_job", lambda: (_ for _ in ()).throw(ValueError("bad task")))
                time.sleep(0.25)
                snap = sched.snapshot()
                self.assertGreaterEqual(snap["total_failed"], 1)
                fail_rec = sched.get_task(fail_id)
                self.assertIsNotNone(fail_rec)
                self.assertEqual(fail_rec["state"], "failed")
            finally:
                sched.stop(timeout_s=2.0)
                logger.close()


class TestHealthMonitor(unittest.TestCase):
    def test_collect_real_metrics(self) -> None:
        monitor = HealthMonitor(base_dir=Path.cwd(), low_memory_threshold_mb=64.0)
        snap = monitor.collect()
        self.assertGreater(snap.disk_total_gb, 0.0)
        self.assertGreater(snap.thread_count, 0)
        self.assertEqual(snap.process_id, os.getpid())
        self.assertGreaterEqual(snap.uptime_s, 0.0)
        # On Windows 10/11 GlobalMemoryStatusEx must return real positive RAM numbers
        if os.name == "nt":
            self.assertIsNotNone(snap.memory_total_mb)
            self.assertGreater(snap.memory_total_mb, 256.0)
            self.assertIsNotNone(snap.memory_used_percent)


class TestEngineLifecycleAndRecovery(unittest.TestCase):
    def _make_engine(self, tmp: str, **overrides) -> NeuralCoreEngine:
        cfg = CoreConfig(
            base_dir=tmp,
            log_file=str(Path(tmp) / "engine.jsonl"),
            health_check_interval_s=30.0,
            recovery_backoff_s=0.01,
            max_recovery_attempts=2,
            **overrides,
        )
        return NeuralCoreEngine(config=cfg)

    def test_startup_honest_states_and_shutdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = self._make_engine(tmp)
            status = engine.start()
            try:
                self.assertEqual(status["engine"]["state"], EngineState.OPERATIONAL.value)
                counts = status["modules"]["summary"]
                self.assertEqual(counts["operational"], 25)
                self.assertEqual(counts["unavailable"], 0)
                self.assertEqual(counts["failed"], 0)

                # Phase 12 Oracle Engine is now a real operational intelligence module
                self.assertEqual(engine.registry.get_module("oracle_engine")["state"], "operational")
                self.assertIsNotNone(engine.oracle_engine)
                self.assertEqual(engine.registry.get_module("oracle_engine")["phase"], "12")
                self.assertEqual(engine.registry.get_module("oracle_engine")["category"], "intelligence")
                self.assertIsNotNone(engine.oracle_engine)
                self.assertTrue(engine.oracle_engine.status()["operational"])
                self.assertTrue(engine.oracle_engine.status()["ok"])
                self.assertTrue(engine.oracle_engine.status()["limitations"])
                self.assertTrue(any("generativ" in item.lower() or "automatikus" in item.lower()
                                    for item in engine.oracle_engine.status()["not_implemented"]))

                # Phase 05 Knowledge Vault, Phase 06 Shadow Memory & Phase 07 Auto Learn are real operational modules
                self.assertEqual(engine.registry.get_module("knowledge_vault")["state"], "operational")
                self.assertEqual(engine.registry.get_module("shadow_memory")["state"], "operational")
                self.assertEqual(engine.registry.get_module("auto_learn")["state"], "operational")
                self.assertIsNotNone(engine.knowledge_vault)
                self.assertIsNotNone(engine.shadow_memory)
                self.assertIsNotNone(engine.auto_learn)

                # Phase 09 Dark Shield is now a real operational security module
                self.assertEqual(engine.registry.get_module("dark_shield")["state"], "operational")
                self.assertIsNotNone(engine.dark_shield)

                # Phase 10 Dark Evolution is now a real operational self-improvement proposal module
                self.assertEqual(engine.registry.get_module("dark_evolution")["state"], "operational")
                self.assertIsNotNone(engine.dark_evolution)
                self.assertFalse(engine.dark_evolution.status()["production_auto_modification"])
                self.assertEqual(engine.registry.get_module("dark_evolution")["phase"], "10")
                self.assertEqual(engine.registry.get_module("dark_evolution")["implemented"], True)

                # Phase 11 Ascension Chat is now a real operational own chat module
                self.assertEqual(engine.registry.get_module("ascension_chat")["state"], "operational")
                self.assertIsNotNone(engine.ascension_chat)
                self.assertEqual(engine.registry.get_module("ascension_chat")["phase"], "11")
                self.assertEqual(engine.registry.get_module("ascension_chat")["implemented"], True)
                self.assertFalse(engine.ascension_chat.status()["security"]["api_keys_in_browser"])

                # Phase 14 DARCK Ascension Simulation Engine is now a real operational simulation module
                self.assertEqual(engine.registry.get_module("simulation_engine")["state"], "operational")
                self.assertIsNotNone(engine.simulation_engine)
                self.assertEqual(engine.registry.get_module("simulation_engine")["phase"], "14")
                self.assertEqual(engine.registry.get_module("simulation_engine")["implemented"], True)
                self.assertTrue(engine.simulation_engine.status()["hypothetical_only"])
                self.assertTrue(engine.simulation_engine.status()["no_external_operations"])

                # Phase 15 Multi-Model Intelligence is now a real operational routing module
                self.assertEqual(engine.registry.get_module("multi_model_intelligence")["state"], "operational")
                self.assertIsNotNone(engine.multi_model_intelligence)
                self.assertEqual(engine.registry.get_module("multi_model_intelligence")["phase"], "15")
                self.assertEqual(engine.registry.get_module("multi_model_intelligence")["implemented"], True)
                self.assertTrue(engine.multi_model_intelligence.status()["free_only_default"])
                self.assertFalse(engine.multi_model_intelligence.status()["allow_paid_models"])

                # Real module stop/start lifecycle
                self.assertTrue(engine.stop_module("health_monitor")["ok"])
                self.assertEqual(engine.registry.get_module("health_monitor")["state"], "inactive")
                self.assertTrue(engine.start_module("health_monitor")["ok"])
                self.assertEqual(engine.registry.get_module("health_monitor")["state"], "operational")
            finally:
                stopped = engine.shutdown()
                self.assertEqual(stopped["engine"]["state"], EngineState.STOPPED.value)
                self.assertFalse(engine.scheduler.is_running)

    def test_dependency_order_and_safe_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = self._make_engine(tmp)
            order_log: list[str] = []
            engine.register_module(_SimpleModule("mod_a", events_log=order_log))
            engine.register_module(_SimpleModule("mod_b", dependencies=("mod_a",), events_log=order_log))
            flaky_ok = _FlakyModule("flaky_recover", fail_starts=1)
            flaky_dead = _FlakyModule("flaky_dead", fail_starts=10)
            engine.register_module(flaky_ok)
            engine.register_module(flaky_dead)

            status = engine.start()
            try:
                self.assertLess(order_log.index("start:mod_a"), order_log.index("start:mod_b"))
                self.assertEqual(engine.registry.get_module("flaky_recover")["state"], "operational")
                self.assertEqual(engine.registry.get_module("flaky_recover")["recovery_attempts"], 1)
                self.assertEqual(engine.registry.get_module("flaky_dead")["state"], "failed")
                # Engine stays alive and marks state DEGRADED due to isolated module failure
                self.assertEqual(status["engine"]["state"], EngineState.DEGRADED.value)
                # Manual restart resets error budget and succeeds once transient issue clears
                flaky_dead.fail_starts = 0
                restart_res = engine.restart_module("flaky_dead")
                self.assertTrue(restart_res["ok"])
                self.assertEqual(engine.registry.get_module("flaky_dead")["state"], "operational")
            finally:
                engine.shutdown()
                self.assertLess(order_log.index("stop:mod_b"), order_log.index("stop:mod_a"))

    def test_disabled_module_is_inactive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = self._make_engine(tmp, disabled_modules=["health_monitor"])
            engine.start()
            try:
                self.assertEqual(engine.registry.get_module("health_monitor")["state"], "inactive")
            finally:
                engine.shutdown()


class TestFlaskIntegration(unittest.TestCase):
    def test_all_pages_and_real_api_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = CoreConfig(
                base_dir=tmp,
                log_file=str(Path(tmp) / "flask_engine.jsonl"),
                health_check_interval_s=30.0,
            )
            engine = NeuralCoreEngine(config=cfg)
            flask_app = create_app(engine=engine, auto_start=True)
            client = flask_app.test_client()
            try:
                pages = [
                    "/", "/neural-core", "/web-hunter", "/knowledge-vault",
                    "/shadow-memory", "/auto-learn", "/deep-reader", "/code-intelligence",
                    "/dark-shield", "/dark-evolution", "/ascension-chat", "/ghost-agent",
                    "/simulation-engine", "/system-logs", "/settings",
                ]
                for p in pages:
                    resp = client.get(p)
                    self.assertEqual(resp.status_code, 200, f"Page failed: {p}")

                status_resp = client.get("/api/engine/status")
                self.assertEqual(status_resp.status_code, 200)
                data = status_resp.get_json()
                self.assertEqual(data["data_mode"], "live_engine")
                self.assertEqual(data["engine"]["state"], "operational")

                # Phase 10 Dark Evolution is live (no UNAVAILABLE modules remain)
                evo_resp = client.get("/api/evolution/status")
                self.assertEqual(evo_resp.status_code, 200)
                evo_status = evo_resp.get_json()
                self.assertEqual(evo_status["phase"], "10")
                self.assertFalse(evo_status["production_auto_modification"])
                self.assertEqual(evo_status["stats"]["proposals_total"], 0)

                # Missing module returns 404
                self.assertEqual(client.post("/api/engine/modules/nope/start").status_code, 404)

                # Live stop + start cycle through API
                self.assertEqual(client.post("/api/engine/modules/health_monitor/stop").status_code, 200)
                self.assertEqual(client.post("/api/engine/modules/health_monitor/start").status_code, 200)

                # Health check, tasks, events, logs, config endpoints
                self.assertEqual(client.post("/api/engine/health-check").status_code, 200)
                self.assertEqual(client.get("/api/engine/tasks").status_code, 200)
                self.assertEqual(client.get("/api/engine/events?limit=10").status_code, 200)
                self.assertEqual(client.get("/api/engine/logs?limit=10").status_code, 200)
                self.assertEqual(client.get("/api/engine/config").status_code, 200)
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
