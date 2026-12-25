"""
DARCK NEURAL CORE — Oracle Engine Tests (Phase 12)
Covers classification, decomposition, planning, routing, real Vault/Memory retrieval,
validation, retry, decision logging, Hungarian output and the HTTP API.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app import create_app
from core import CoreConfig, NeuralCoreEngine


class OracleEngineTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="oracle_engine_test_")
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        cfg = CoreConfig(
            base_dir=str(base),
            log_file=str(base / "logs" / "engine.jsonl"),
            health_check_interval_s=30.0,
            recovery_backoff_s=0.01,
            max_recovery_attempts=1,
        )
        self.engine = NeuralCoreEngine(config=cfg)
        self.addCleanup(self.engine.shutdown)
        self.engine.start()

        self.oracle = self.engine.oracle_engine
        self.vault = self.engine.knowledge_vault
        self.memory = self.engine.shadow_memory
        self.vault.create_knowledge(
            title="Voyager küldetés",
            content=(
                "A Voyager 1 az emberiség első küldetése, amely a Naprendszer kívülre ért. "
                "A küldetés nemes felszínt hagyta háttérbe a csillagközi közeg vizsgálatához."
            ),
            provenance={"origin": "manual", "origin_ref": "oracle-test"},
            category="general",
            confidence=0.9,
            verification_status="verified",
            verified_by="teszt",
        )
        self.memory.create_memory(
            title="Voyager emlék",
            content="A felhasználó korábban a Voyager küldetésről kérdezett.",
            approval={"approved_by": "user", "note": "teszt", "approved": True},
            category="fact",
            importance=0.8,
        )

    def _analyze(self, request: str, **kwargs):
        return self.oracle.analyze(request, **kwargs)

    def _plan_dependencies_valid(self, attempt) -> bool:
        ids = {step["step_id"] for step in attempt["plan"]}
        positions = {step["step_id"]: index for index, step in enumerate(attempt["plan"])}
        for step in attempt["plan"]:
            if any(dep not in ids for dep in step["dependencies"]):
                return False
            if any(positions[dep] >= positions[step["step_id"]] for dep in step["dependencies"]):
                return False
        return True

    def test_knowledge_query_uses_real_vault_and_memory(self) -> None:
        result = self._analyze(
            "Milyen tudás van a Voyager küldetésről? Mondd el a fő pontokat, majd készíts összefoglalót és ellenőrizd, hogy hiányzik-e valami."
        )
        self.assertTrue(result.get("ok"))
        self.assertEqual(result["status"], "ok")
        attempt = result["attempts"][0]
        self.assertEqual(attempt["classification"]["intent"], "knowledge_query")
        self.assertGreaterEqual(attempt["classification"]["confidence"], 0.6)
        self.assertEqual(attempt["selected_module"]["module"], "knowledge_vault")
        self.assertIn("shadow_memory", [m["module"] for m in result["final"]["selected_modules"]])
        self.assertGreaterEqual(len(attempt["plan"]), 3)
        self.assertTrue(self._plan_dependencies_valid(attempt))
        sources = {item["source"] for item in attempt["evidence"]}
        self.assertIn("knowledge_vault", sources)
        self.assertIn("shadow_memory", sources)
        vault_evidence = [e for e in attempt["evidence"] if e["source"] == "knowledge_vault"]
        self.assertTrue(any("Voyager" in e["title"] or "Voyager" in e["snippet"] for e in vault_evidence))
        self.assertTrue(result["final"]["message_hu"].startswith("Megértettem a kérést"))
        self.assertIn("Végrehajtási terv", result["final"]["message_hu"])
        self.assertTrue(result["decision_id"].startswith("oracle-"))
        self.assertEqual(result["final"]["execution"]["performed"], False)

    def test_complex_task_is_decomposed_and_planned(self) -> None:
        result = self._analyze(
            "Vizsgáld el a projekt kódrészleteit, találd meg a hibákat, majd javasold javítást és írj teszteket."
        )
        self.assertTrue(result.get("ok"))
        attempt = result["attempts"][0]
        self.assertEqual(attempt["classification"]["intent"], "code_analysis")
        self.assertEqual(attempt["classification"]["complexity"], "complex")
        self.assertGreaterEqual(len(attempt["subtasks"]), 2)
        self.assertGreaterEqual(len(attempt["plan"]), 4)
        self.assertEqual(attempt["selected_module"]["module"], "code_intelligence")
        self.assertTrue(self._plan_dependencies_valid(attempt))
        self.assertTrue(all(step["module"] for step in attempt["plan"]))
        self.assertTrue(any(step["retryable"] for step in attempt["plan"]))

    def test_memory_recall_selects_shadow_memory(self) -> None:
        result = self._analyze("Emlékezz, mit mondtál korábban a Voyager küldetésről.")
        self.assertTrue(result.get("ok"))
        attempt = result["attempts"][0]
        self.assertEqual(attempt["classification"]["intent"], "memory_recall")
        self.assertEqual(attempt["selected_module"]["module"], "shadow_memory")
        self.assertTrue(any(e["source"] == "shadow_memory" for e in attempt["evidence"]))
        self.assertTrue(any("Voyager" in e["snippet"] or "Voyager" in e["title"] for e in attempt["evidence"]))

    def test_ambiguous_request_requests_clarification_and_retries(self) -> None:
        result = self._analyze("Valami dolgot szeretnék kérdezni.")
        self.assertTrue(result.get("ok"))
        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(len(result["attempts"]), 3)
        self.assertEqual(result["attempts"][0]["classification"]["intent"], "ambiguous")
        self.assertTrue(result["final"]["clarification_questions"])
        self.assertIn("pontosítsd", result["final"]["message_hu"].lower())
        self.assertFalse(result["attempts"][0]["validation"]["valid"])

    def test_max_attempts_is_respected(self) -> None:
        result = self._analyze("Valami dolgot szeretnék kérdezni.", max_attempts=1)
        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(len(result["attempts"]), 1)

    def test_empty_store_reports_no_evidence_without_fake_answers(self) -> None:
        result = self._analyze("Milyen tudás van egy teljesen új és még nem dokumentált témáról?")
        self.assertTrue(result.get("ok"))
        attempt = result["attempts"][0]
        self.assertEqual(attempt["classification"]["intent"], "knowledge_query")
        self.assertEqual(attempt["evidence"], [])
        self.assertEqual(attempt["validation"]["uncertainty_level"], "medium")
        self.assertIn("nem találtak releváns rekordot", result["final"]["message_hu"])
        self.assertNotIn("Voyager", result["final"]["message_hu"])

    def test_include_context_false_skips_retrieval(self) -> None:
        result = self._analyze("Milyen tudás van a Voyager küldetésről?", include_context=False)
        attempt = result["attempts"][0]
        self.assertEqual(attempt["classification"]["intent"], "knowledge_query")
        self.assertEqual(attempt["evidence"], [])
        self.assertTrue(result["final"]["message_hu"])

    def test_decision_log_is_persisted_and_retry_links_to_original(self) -> None:
        first = self._analyze("Milyen tudás van a Voyager küldetésről?")
        self.assertTrue(first.get("ok"))
        listed = self.oracle.decisions(10)
        self.assertTrue(listed.get("ok"))
        self.assertIn(first["decision_id"], [item["decision_id"] for item in listed["items"]])
        fetched = self.oracle.get_decision(first["decision_id"])
        self.assertTrue(fetched.get("ok"))
        self.assertEqual(fetched["decision"]["status"], "ok")
        self.assertEqual(len(fetched["decision"]["attempts"]), 1)
        self.assertIn("plan", fetched["decision"]["final"])
        self.assertIn("validation", fetched["decision"]["attempts"][0])

        retry = self.oracle.retry_decision(first["decision_id"])
        self.assertTrue(retry.get("ok"))
        self.assertNotEqual(retry["decision_id"], first["decision_id"])
        self.assertEqual(retry.get("retry_of"), first["decision_id"])
        self.assertEqual(retry["status"], "ok")

    def test_api_endpoints_analyze_status_decisions_and_retry(self) -> None:
        client = create_app(engine=self.engine, auto_start=False).test_client()
        analyzed = client.post("/api/oracle/analyze", json={"query": "Milyen tudás van a Voyager küldetésről?"})
        self.assertEqual(analyzed.status_code, 200)
        body = analyzed.get_json()
        self.assertTrue(body.get("ok"))
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["attempts"][0]["selected_module"]["module"], "knowledge_vault")
        self.assertIn("Megértettem", body["final"]["message_hu"])

        status = client.get("/api/oracle/status")
        self.assertEqual(status.status_code, 200)
        self.assertTrue(status.get_json()["ok"])
        self.assertEqual(status.get_json()["phase"], "12")

        decisions = client.get("/api/oracle/decisions?limit=10")
        self.assertEqual(decisions.status_code, 200)
        self.assertTrue(any(item["decision_id"] == body["decision_id"] for item in decisions.get_json()["items"]))

        detail = client.get(f"/api/oracle/decisions/{body['decision_id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertTrue(detail.get_json()["ok"])

        retry = client.post(f"/api/oracle/decisions/{body['decision_id']}/retry")
        self.assertEqual(retry.status_code, 200)
        self.assertTrue(retry.get_json()["ok"])
        self.assertEqual(retry.get_json()["retry_of"], body["decision_id"])

    def test_engine_registration_and_status(self) -> None:
        record = self.engine.registry.get_module("oracle_engine")
        self.assertEqual(record["state"], "operational")
        self.assertEqual(record["phase"], "12")
        self.assertTrue(record["implemented"])
        self.assertIsNotNone(self.engine.oracle_engine)
        status = self.oracle.status()
        self.assertTrue(status["ok"])
        self.assertEqual(status["method"], "rule_based_heuristics")
        self.assertTrue(status["limitations"])
        self.assertTrue(status["not_implemented"])
        self.assertTrue(status["dependencies"]["knowledge_vault"])
        self.assertTrue(status["dependencies"]["shadow_memory"])


if __name__ == "__main__":
    unittest.main()