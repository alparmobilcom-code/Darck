"""
DARCK NEURAL CORE — Shadow Memory Automated Test Suite (Phase 06)
Covers user approval, privacy/secret/PII protections, CRUD, categorization,
importance, expiration, related memories, DARCKCHAT GPT retrieval, migrations,
export/backup, engine lifecycle, and Flask APIs.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import create_app
from core import CoreConfig, NeuralCoreEngine
from shadow_memory import (
    MemoryConfig,
    SecretDetectedError,
    SensitivePiIDetectedError,
    ShadowMemoryService,
    ShadowMemoryStore,
    redact_text,
    screen_text,
)
from shadow_memory.migrations import LATEST_SCHEMA_VERSION, _migration_v1


def _approval(by: str = "test-user", note: str = "explicit consent to remember") -> dict:
    return {"approved": True, "approved_by": by, "note": note}


class TestMigrations(unittest.TestCase):
    def test_fresh_schema_and_idempotent_reopen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "data" / "memory.db"
            backups = Path(tmp) / "data" / "backups"
            store = ShadowMemoryStore(db_path=db, backup_dir=backups)
            try:
                self.assertEqual(store.schema_version, LATEST_SCHEMA_VERSION)
                self.assertEqual(len(store.migration_info["migrations_run"]), 2)
                from shadow_memory.models import Approval, MemoryItem

                item, created = store.create_memory(
                    MemoryItem(
                        title="Baseline memory",
                        content="Survives reopen.",
                        approval=Approval.from_dict(_approval()),
                    )
                )
                self.assertTrue(created)
                self.assertIsNotNone(item.memory_id)
            finally:
                store.close()

            reopened = ShadowMemoryStore(db_path=db, backup_dir=backups)
            try:
                self.assertEqual(reopened.migration_info["migrations_run"], [])
                self.assertEqual(reopened.stats()["total_items"], 1)
                self.assertEqual(list(backups.glob("*.db")), [])
            finally:
                reopened.close()

    def test_upgrade_from_v1_preserves_rows_and_quarantines_legacy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "data" / "legacy.db"
            backups = Path(tmp) / "data" / "backups"
            db.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(db))
            try:
                _migration_v1(conn)
                conn.execute(
                    """
                    INSERT INTO sm_memory (title, content, category, importance, created_at, updated_at, content_hash)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    ("Legacy note", "Original v1 memory row.", "note", 0.6, "2025-01-01T00:00:00Z", "2025-01-01T00:00:00Z", "oldhash"),
                )
                conn.execute(
                    "CREATE TABLE sm_schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
                )
                conn.execute(
                    "INSERT INTO sm_schema_migrations VALUES (1, 'initial_memory_schema', '2025-01-01T00:00:00Z')"
                )
                conn.commit()
            finally:
                conn.close()

            store = ShadowMemoryStore(db_path=db, backup_dir=backups)
            try:
                self.assertEqual(store.migration_info["migrations_run"], [2])
                self.assertEqual(store.stats()["total_items"], 1)
                legacy = store.list_memories()[0]
                self.assertEqual(legacy.title, "Legacy note")
                self.assertEqual(legacy.content, "Original v1 memory row.")
                self.assertFalse(legacy.approval.approved)
                self.assertTrue(legacy.quarantined)
                self.assertFalse(store.is_retrievable(legacy))
                self.assertEqual(store.retrieve_context("Legacy"), [])
                service = ShadowMemoryService(store=store)
                approved = service.approve_memory(legacy.memory_id, approved_by="owner", note="Reviewed legacy memory")
                self.assertTrue(approved["ok"])
                self.assertEqual(len(store.retrieve_context("Legacy")), 1)
                backups_v1 = list(backups.glob("memory_pre_upgrade_v1_to_v2_*.db"))
                self.assertEqual(len(backups_v1), 1)
                bconn = sqlite3.connect(str(backups_v1[0]))
                try:
                    self.assertEqual(bconn.execute("SELECT COUNT(*) FROM sm_memory").fetchone()[0], 1)
                finally:
                    bconn.close()
            finally:
                store.close()


class TestPrivacyProtections(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        cfg = MemoryConfig(
            base_dir=self.tmp.name,
            db_path=str(Path(self.tmp.name) / "memory.db"),
            backup_dir=str(Path(self.tmp.name) / "backups"),
        )
        self.service = ShadowMemoryService(config=cfg)

    def tearDown(self) -> None:
        self.service.close()
        self.tmp.cleanup()

    def test_explicit_approval_is_mandatory(self) -> None:
        with self.assertRaises(ValueError):
            self.service.create_memory(title="T", content="C", approval={})
        with self.assertRaises(ValueError):
            self.service.create_memory(title="T", content="C", approval={"approved": False, "approved_by": "u"})
        with self.assertRaises(ValueError):
            self.service.create_memory(title="T", content="C", approval={"approved": True, "approved_by": ""})
        self.assertEqual(self.service.store.stats()["total_items"], 0)

    def test_secrets_are_never_stored(self) -> None:
        secret_payloads = [
            ("db password", "DB_PASSWORD=SuperSecretValue123!"),
            ("openai key", "Use sk-abcdefghijklmnopqrstuvwxyz123456 for the client"),
            ("aws key", "AKIAIOSFODNN7EXAMPLE"),
            ("github token", "ghp_1234567890abcdefghijklmnopqrstuvwx"),
            ("bearer token", "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc123def456"),
            ("private key", "-----BEGIN RSA PRIVATE KEY-----"),
        ]
        for label, payload in secret_payloads:
            with self.subTest(label=label):
                with self.assertRaises(SecretDetectedError) as ctx:
                    self.service.create_memory(
                        title=f"Secret test {label}",
                        content=f"Here is a credential: {payload}",
                        approval=_approval(),
                    )
                self.assertNotIn("SuperSecretValue", str(ctx.exception))
                self.assertNotIn("AKIAIOSFODNN7EXAMPLE", str(ctx.exception))
        self.assertEqual(self.service.store.stats()["total_items"], 0)

        # Approval note is screened too
        with self.assertRaises(SecretDetectedError):
            self.service.create_memory(
                title="Hidden in approval", content="Benign content",
                approval=_approval(note="password: MyHiddenPass123"),
            )
        self.assertEqual(self.service.store.stats()["total_items"], 0)

    def test_sensitive_pii_never_stored_silently(self) -> None:
        pii_payloads = [
            ("email", "Contact jane.doe@example.com for details"),
            ("ssn", "National id 123-45-6789 was mentioned"),
            ("card", "Card number 4111 1111 1111 1111 was used"),
            ("phone", "Call +1 415 555 2671 tomorrow"),
        ]
        for label, payload in pii_payloads:
            with self.subTest(label=label):
                with self.assertRaises(SensitivePiIDetectedError):
                    self.service.create_memory(title=f"PII {label}", content=payload, approval=_approval())
        self.assertEqual(self.service.store.stats()["total_items"], 0)

        # Explicit acknowledgment allows storage, visibly labeled and auditable
        res = self.service.create_memory(
            title="Acknowledged contact",
            content="Contact jane.doe@example.com for details",
            approval=_approval(),
            allow_sensitive_pii=True,
            pii_acknowledgment_note="User explicitly consents to storing this contact email",
        )
        self.assertTrue(res["ok"])
        self.assertTrue(res["memory"]["privacy"]["sensitive_pii_detected"])
        self.assertTrue(res["memory"]["privacy"]["pii_explicitly_allowed"])
        self.assertTrue(self.service.store.is_retrievable(self.service.store.get_memory(res["memory"]["id"])))
        context = self.service.retrieve_for_darckchat_gpt("contact")
        self.assertIn("SENSITIVE PII — USER ACKNOWLEDGED", context["context_text"])

        # Acknowledgment keywords alone without allow_sensitive_pii=True are refused
        with self.assertRaises(SensitivePiIDetectedError):
            self.service.create_memory(
                title="Unacknowledged PII", content="Email bob@example.org",
                approval=_approval(), allow_sensitive_pii=False,
                pii_acknowledgment_note="I approve storing this",
            )

    def test_editing_cannot_smuggle_secrets_or_pii(self) -> None:
        item_id = self.service.create_memory(
            title="Clean memory", content="Benign notes about architecture.", approval=_approval()
        )["memory"]["id"]
        res = self.service.update_memory(item_id, content="New content with api_key = sk-" + "a" * 30)
        self.assertFalse(res["ok"])
        self.assertEqual(self.service.get_memory(item_id)["content"], "Benign notes about architecture.")
        pii_res = self.service.update_memory(item_id, content="My email is alice@example.net")
        self.assertFalse(pii_res["ok"])
        self.assertEqual(pii_res["conflict"], "privacy")
        self.assertIn("email_address", pii_res["privacy_screening"]["pii_categories"])
        self.assertEqual(self.service.get_memory(item_id)["content"], "Benign notes about architecture.")

    def test_privacy_audit_and_redaction_helper(self) -> None:
        self.service.create_memory(title="Safe", content="Plain architecture notes.", approval=_approval())
        secrets, pii = screen_text("api_key=sk-" + "b" * 30 + " mail me at a@b.co")
        self.assertIn("api_key", secrets)
        self.assertIn("email_address", pii)
        redacted = redact_text("api_key=sk-" + "b" * 30)
        self.assertIn("[REDACTED-SECRET]", redacted)
        self.assertNotIn("sk-" + "b" * 30, redacted)
        audit = self.service.privacy_audit()
        self.assertEqual(audit["scanned"], 1)
        self.assertEqual(audit["records_with_secrets"], 0)
        self.assertEqual(audit["unapproved_or_quarantined"], 0)


class TestMemoryCreationRetrievalUpdateDeletion(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        cfg = MemoryConfig(
            base_dir=self.tmp.name,
            db_path=str(Path(self.tmp.name) / "memory.db"),
            backup_dir=str(Path(self.tmp.name) / "backups"),
        )
        self.service = ShadowMemoryService(config=cfg)

    def tearDown(self) -> None:
        self.service.close()
        self.tmp.cleanup()

    def test_create_edit_delete_history_and_duplicates(self) -> None:
        first = self.service.create_memory(
            title="SQLite lightweight indexing",
            content="Shadow Memory uses SQLite with FTS5 for contextual lookup.",
            approval=_approval(),
            scope="user", category="context", tags=["sqlite", "fts5"], importance=0.72,
        )
        self.assertTrue(first["ok"] and first["created"])
        mid = first["memory"]["id"]
        self.assertEqual(first["memory"]["revision"], 1)
        self.assertEqual(first["memory"]["importance_label"], "high")

        dup = self.service.create_memory(
            title="sqlite lightweight indexing",
            content="Shadow Memory uses SQLite with FTS5 for contextual lookup.",
            approval=_approval("other-user"),
        )
        self.assertTrue(dup["duplicate"])
        self.assertEqual(dup["memory"]["id"], mid)
        self.assertEqual(self.service.store.stats()["total_items"], 1)

        edited = self.service.update_memory(mid, content="Updated FTS5 indexing description.", actor="test-user")
        self.assertTrue(edited["ok"])
        self.assertEqual(edited["memory"]["revision"], 2)
        self.assertEqual(edited["memory"]["content"], "Updated FTS5 indexing description.")
        hist = [h["action"] for h in self.service.get_history(memory_id=mid)["items"]]
        self.assertIn("created", hist)
        self.assertIn("updated", hist)
        self.assertIn("superseded_by_update", hist)

        self.assertTrue(self.service.delete_memory(mid)["ok"])
        self.assertIsNone(self.service.get_memory(mid))
        self.assertTrue(any(h["action"] == "deleted" for h in self.service.get_history(memory_id=mid)["items"]))

    def test_project_memory_conversation_summary_categories_and_importance(self) -> None:
        proj = self.service.create_project_memory(
            project="DarckCore", title="4 GB RAM budget", content="Keep worker pools bounded on 4 GB RAM.",
            approval=_approval(), tags=["performance"], importance=0.86, pinned=True,
        )
        self.assertEqual(proj["memory"]["scope"], "project")
        self.assertEqual(proj["memory"]["category"], "project")
        self.assertEqual(proj["memory"]["project"], "DarckCore")
        self.assertGreaterEqual(proj["memory"]["effective_importance"], 0.90)

        with self.assertRaises(ValueError):
            self.service.create_project_memory(project="", title="Bad", content="Bad", approval=_approval())

        summary = self.service.summarize_conversation(
            summary="User requested Phase 06 Shadow Memory with strict privacy.",
            session_id="sess-42", approval=_approval(), turn_count=6,
        )
        self.assertEqual(summary["memory"]["scope"], "conversation")
        self.assertEqual(summary["memory"]["category"], "conversation_summary")
        self.assertEqual(summary["memory"]["conversation_turn_count"], 6)
        self.assertEqual(summary["memory"]["session_id"], "sess-42")

        by_scope = self.service.list_memories(scope="project")["items"]
        self.assertEqual(len(by_scope), 1)
        by_category = self.service.list_memories(category="conversation_summary")["items"]
        self.assertEqual(len(by_category), 1)
        self.assertIn("project", {c["category"] for c in self.service.store.categories()})
        self.assertIn("DarckCore", {p["project"] for p in self.service.store.projects()})

    def test_expiration_settings_and_retrieval_exclusion(self) -> None:
        expired = self.service.create_memory(
            title="Old expired note", content="Temporary obsolete note.",
            approval=_approval(), retention_policy="ttl", ttl_days=1,
        )["memory"]
        # Force expiration in the past through explicit setting
        self.service.set_expiration(expired["id"], expires_at="2020-01-01T00:00:00+00:00")
        self.assertTrue(self.service.get_memory(expired["id"])["is_expired"])

        permanent = self.service.create_memory(
            title="Permanent preference", content="User prefers dark violet accents.",
            approval=_approval(), retention_policy="permanent", ttl_days=None,
        )["memory"]
        self.assertIsNone(permanent["expires_at"])
        self.assertFalse(self.service.get_memory(permanent["id"])["is_expired"])

        self.assertEqual(len(self.service.list_memories()["items"]), 2)  # inspection shows all
        retrievable = self.service.list_memories(only_retrievable=True)["items"]
        self.assertEqual(len(retrievable), 1)
        self.assertEqual(retrievable[0]["id"], permanent["id"])

        context = self.service.retrieve_for_darckchat_gpt("violet")
        self.assertEqual(context["count"], 1)
        self.assertIn("dark violet accents", context["context_text"])
        self.assertNotIn("Temporary obsolete note", context["context_text"])
        self.assertGreaterEqual(context["exclusions"]["expired"], 1)

        # Explicit expiration update can restore a memory
        restored = self.service.set_expiration(expired["id"], retention_policy="permanent", clear_expiration=True)
        self.assertTrue(restored["ok"])
        self.assertEqual(self.service.retrieve_for_darckchat_gpt("obsolete")["count"], 1)

    def test_contextual_retrieval_ranking_search_and_related_connections(self) -> None:
        a = self.service.create_memory(
            title="Dark violet UI tokens", content="User prefers dark violet accent tokens in Flask templates.",
            approval=_approval(), importance=0.60, tags=["ui", "style"],
        )["memory"]
        b = self.service.create_memory(
            title="4 GB RAM constraint", content="Bound background workers to fit a 4 GB RAM budget.",
            approval=_approval(), importance=0.95, tags=["performance"],
        )["memory"]
        c = self.service.create_memory(
            title="Related UI theme context", content="Dark violet accent tokens pair with deep navy surfaces.",
            approval=_approval(), importance=0.40, tags=["ui", "theme"],
        )["memory"]

        search = self.service.search_memories("violet")
        self.assertEqual(len(search["items"]), 2)
        self.assertIn(search["search_mode"], ("fts5", "like"))
        self.assertTrue(self.service.search_memories('"violet" OR * AND NOT :')["ok"])

        ranked = self.service.retrieve_for_darckchat_gpt("violet accent tokens", limit=3)["memories"]
        self.assertEqual(ranked[0]["memory_id"], a["id"])
        self.assertIn("lexical_match", [r["retrieval_reason"] for r in ranked])
        self.assertEqual(self.service.get_memory(a["id"])["access_count"], 1)

        rel = self.service.add_relationship(a["id"], b["id"], "relates_to", "both are user preferences")
        self.assertTrue(rel["ok"])
        self.assertEqual(len(self.service.get_relationships(a["id"])["items"]), 1)
        self.assertEqual(len(self.service.get_relationships(b["id"])["items"]), 1)
        self.assertFalse(self.service.add_relationship(a["id"], a["id"], "relates_to")["ok"])
        self.assertFalse(self.service.add_relationship(a["id"], 99999, "relates_to")["ok"])

        related = self.service.get_related_memories(a["id"])["items"]
        related_ids = {r["memory"]["id"] for r in related}
        self.assertIn(b["id"], related_ids)
        self.assertIn(c["id"], related_ids)  # semantic similarity via shared tokens/tags
        self.assertTrue(self.service.remove_relationship(a["id"], rel["relationship"]["relationship_id"])["ok"])

        context = self.service.retrieve_for_darckchat_gpt("violet accent tokens", limit=4)
        self.assertEqual(context["interface"], "darckchat_gpt_context_v1")
        self.assertIn("# Approved Shadow Memory Context", context["context_text"])
        self.assertGreaterEqual(context["count"], 2)

    def test_export_and_backup(self) -> None:
        mid = self.service.create_memory(
            title="Exportable memory", content="Provenance of approval must export.",
            approval=_approval("alice"), tags=["export"],
        )["memory"]["id"]
        exported = self.service.export("json")["data"]
        self.assertEqual(exported["format"], "darck_shadow_memory_export")
        self.assertIn("never stored silently", exported["disclaimer"])
        self.assertEqual(len(exported["items"]), 1)
        self.assertEqual(exported["items"][0]["approval"]["approved_by"], "alice")
        self.assertEqual(exported["items"][0]["id"], mid)

        md = self.service.export("markdown")["markdown"]
        self.assertIn("- **Approval:** alice", md)
        self.assertIn("Exportable memory", md)

        path = self.service.backup()
        self.assertTrue(path.exists())
        conn = sqlite3.connect(str(path))
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sm_memory").fetchone()[0], 1)
        finally:
            conn.close()
        with self.assertRaises(ValueError):
            self.service.export("csv")


class TestFlaskApiAndEngineIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        cfg = CoreConfig(
            base_dir=self.tmp.name,
            log_file=str(Path(self.tmp.name) / "engine.jsonl"),
            health_check_interval_s=30.0,
        )
        self.engine = NeuralCoreEngine(config=cfg)
        self.app = create_app(engine=self.engine, auto_start=True)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.engine.shutdown()
        self.tmp.cleanup()

    def test_dashboard_uses_real_database(self) -> None:
        self.engine.shadow_memory.create_memory(
            title="Live approved memory", content="Rendered from SQLite.", approval=_approval()
        )
        resp = self.client.get("/shadow-memory")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Live approved memory", html)
        self.assertNotIn("Local UI Demo", html)
        self.assertNotIn("illustrative placeholders only", html)
        self.assertIn("Privacy policy", html)

    def test_api_crud_privacy_and_retrieval(self) -> None:
        status = self.client.get("/api/memory/status").get_json()
        self.assertTrue(status["operational"])
        self.assertTrue(status["approval_required"])
        self.assertTrue(status["secrets_never_stored"])

        no_approval = self.client.post("/api/memory", json={"title": "X", "content": "Y"})
        self.assertEqual(no_approval.status_code, 400)

        secret = self.client.post("/api/memory", json={
            "title": "Bad", "content": "api_key = sk-" + "a" * 30, "approval": _approval(),
        })
        self.assertEqual(secret.status_code, 422)
        self.assertIn("api_key", secret.get_json()["privacy_screening"]["secret_categories"])
        self.assertTrue(secret.get_json()["privacy_screening"]["has_secrets"])

        pii = self.client.post("/api/memory", json={
            "title": "Bad PII", "content": "Email me at secret.person@example.com", "approval": _approval(),
        })
        self.assertEqual(pii.status_code, 422)

        created = self.client.post("/api/memory", json={
            "title": "API memory", "content": "Approved via REST API.",
            "approval": _approval("api-user"), "scope": "project", "project": "Phase06",
            "category": "context", "tags": ["api", "memory"], "importance": 0.75, "ttl_days": 30,
        })
        self.assertEqual(created.status_code, 201)
        mid = created.get_json()["memory"]["id"]
        self.assertTrue(created.get_json()["memory"]["approval"]["approved"])
        self.assertFalse(created.get_json()["memory"]["quarantined"])

        dup = self.client.post("/api/memory", json={
            "title": "api memory", "content": "Approved via REST API.", "approval": _approval(),
        })
        self.assertEqual(dup.status_code, 200)
        self.assertTrue(dup.get_json()["duplicate"])

        listed = self.client.get("/api/memory?q=REST&scope=project").get_json()
        self.assertEqual(len(listed["items"]), 1)
        self.assertEqual(listed["items"][0]["id"], mid)

        patched = self.client.patch(f"/api/memory/{mid}", json={"content": "Approved and updated via REST API."})
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.get_json()["memory"]["revision"], 2)

        pinned = self.client.post(f"/api/memory/{mid}/pin", json={"pinned": True})
        self.assertEqual(pinned.status_code, 200)
        self.assertTrue(pinned.get_json()["memory"]["pinned"])

        exp = self.client.post(f"/api/memory/{mid}/expiration", json={"retention_policy": "permanent", "clear_expiration": True})
        self.assertEqual(exp.status_code, 200)
        self.assertIsNone(exp.get_json()["memory"]["expires_at"])

        summary = self.client.post("/api/memory/summarize", json={
            "summary": "Discussed Phase 06 privacy gates.", "session_id": "api-session",
            "approval": _approval(), "turn_count": 4,
        })
        self.assertEqual(summary.status_code, 201)
        self.assertEqual(summary.get_json()["memory"]["category"], "conversation_summary")

        other = self.client.post("/api/memory", json={
            "title": "Second API memory", "content": "Relationship target.",
            "approval": _approval(), "importance": 0.9,
        }).get_json()["memory"]
        rel = self.client.post(f"/api/memory/{mid}/relationships", json={
            "target_id": other["id"], "relation_type": "supports",
        })
        self.assertEqual(rel.status_code, 201)
        self.assertEqual(self.client.get(f"/api/memory/{mid}/related").status_code, 200)
        self.assertEqual(self.client.get(f"/api/memory/{mid}/history").status_code, 200)
        self.assertEqual(self.client.get("/api/memory/history").status_code, 200)
        self.assertEqual(self.client.get("/api/memory/privacy-audit").status_code, 200)
        self.assertEqual(self.client.get("/api/memory/duplicates").status_code, 200)
        self.assertEqual(self.client.get("/api/memory/export?format=json").status_code, 200)
        self.assertEqual(self.client.get("/api/memory/export?format=markdown&download=1").status_code, 200)
        self.assertEqual(self.client.post("/api/memory/backup").status_code, 201)

        context = self.client.post("/api/memory/retrieve", json={"query": "Approved updated", "limit": 5}).get_json()
        self.assertEqual(context["interface"], "darckchat_gpt_context_v1")
        self.assertIn("Approved and updated via REST API.", context["context_text"])

        self.assertEqual(self.client.delete(f"/api/memory/{mid}/relationships/{rel.get_json()['relationship']['relationship_id']}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/memory/{mid}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/memory/{mid}").status_code, 404)
        self.assertEqual(self.client.post("/api/memory/9999/pin").status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
