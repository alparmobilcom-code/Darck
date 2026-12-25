"""
DARCK NEURAL CORE — Knowledge Vault Automated Test Suite (Phase 05)
Covers additive migrations without data loss, CRUD, FTS5/LIKE search, duplicates,
categories/tags, sources, relationships, provenance, epistemic safety, history,
export/backup, Deep Reader ingestion, engine lifecycle, and Flask APIs.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import create_app
from core import CoreConfig, NeuralCoreEngine
from knowledge_vault import (
    CONFIRMED_CONFIDENCE_THRESHOLD,
    KnowledgeItem,
    KnowledgeVaultService,
    KnowledgeVaultStore,
    Provenance,
    UnverifiedKnowledgeError,
    VaultConfig,
)
from knowledge_vault.migrations import LATEST_SCHEMA_VERSION, MigrationManager, _migration_v1


def _provenance(ref: str = "https://example.org/note-1", **extra) -> dict:
    data = {
        "origin_type": "web",
        "origin_ref": ref,
        "author": "test-collector",
        "method": "manual_test",
        "source_url": "https://example.org/note-1",
    }
    data.update(extra)
    return data


class TestMigrations(unittest.TestCase):
    def test_fresh_schema_and_idempotent_reopen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "data" / "vault.db"
            backups = Path(tmp) / "data" / "backups"
            store = KnowledgeVaultStore(db_path=db, backup_dir=backups)
            try:
                self.assertEqual(store.schema_version, LATEST_SCHEMA_VERSION)
                self.assertEqual(len(store.migration_info["migrations_run"]), 2)
                self.assertIsInstance(store.fts_enabled, bool)
                item, created = store.create_item(
                    KnowledgeItem(
                        title="Migration baseline",
                        content="Persistent knowledge survives upgrades.",
                        provenance=Provenance.from_dict(_provenance()),
                    )
                )
                self.assertTrue(created)
                self.assertIsNotNone(item.item_id)
            finally:
                store.close()

            reopened = KnowledgeVaultStore(db_path=db, backup_dir=backups)
            try:
                self.assertEqual(reopened.migration_info["migrations_run"], [])
                self.assertEqual(reopened.stats()["total_items"], 1)
                self.assertEqual(list(backups.glob("*.db")), [])
            finally:
                reopened.close()

    def test_upgrade_from_v1_preserves_rows_and_backs_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "data" / "legacy.db"
            backups = Path(tmp) / "data" / "backups"
            db.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(db))
            try:
                _migration_v1(conn)
                conn.execute(
                    """
                    INSERT INTO kv_knowledge (title, content, summary, category, content_hash, created_by, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    ("Legacy fact", "Original row created before v2.", "", "notes", "hash123", "legacy_user", "2025-01-01T00:00:00Z", "2025-01-01T00:00:00Z"),
                )
                conn.execute(
                    """
                    CREATE TABLE kv_schema_migrations (
                        version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO kv_schema_migrations (version, name, applied_at) VALUES (1, 'initial_knowledge_schema', '2025-01-01T00:00:00Z')"
                )
                conn.commit()
            finally:
                conn.close()

            store = KnowledgeVaultStore(db_path=db, backup_dir=backups)
            try:
                self.assertEqual(store.migration_info["migrations_run"], [2])
                self.assertEqual(store.stats()["total_items"], 1)
                item = store.list_items()[0]
                self.assertEqual(item.title, "Legacy fact")
                self.assertEqual(item.content, "Original row created before v2.")
                self.assertEqual(item.provenance.origin_type, "import")
                self.assertIn("legacy:v1:", item.provenance.origin_ref)
                self.assertEqual(item.verification_status, "unverified")
                self.assertFalse(item.is_confirmed)
                self.assertEqual(len(list(backups.glob("pre_upgrade_v1_to_v2_*.db"))), 1)

                # Backup itself contains the untouched legacy row
                backup_file = next(backups.glob("pre_upgrade_v1_to_v2_*.db"))
                bconn = sqlite3.connect(str(backup_file))
                try:
                    count = bconn.execute("SELECT COUNT(*) FROM kv_knowledge").fetchone()[0]
                    self.assertEqual(count, 1)
                finally:
                    bconn.close()
            finally:
                store.close()


class TestKnowledgeCRUDAndEpistemicSafety(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        cfg = VaultConfig(
            base_dir=self.tmp.name,
            db_path=str(Path(self.tmp.name) / "vault.db"),
            backup_dir=str(Path(self.tmp.name) / "backups"),
        )
        self.service = KnowledgeVaultService(config=cfg)

    def tearDown(self) -> None:
        self.service.close()
        self.tmp.cleanup()

    def test_provenance_required_and_unverified_default(self) -> None:
        with self.assertRaises(ValueError):
            self.service.create_knowledge(title="No provenance", content="Should fail", provenance={})
        with self.assertRaises(ValueError):
            self.service.create_knowledge(title="No verifier", content="Should fail", provenance=_provenance(), verification_status="verified")

        res = self.service.create_knowledge(
            title="Unconfirmed observation",
            content="Unverified claim about the system.",
            provenance=_provenance(),
            category="observation",
            tags=["system", "draft", "system"],
            confidence=0.55,
        )
        self.assertTrue(res["ok"])
        self.assertFalse(res["duplicate"])
        self.assertFalse(res["is_confirmed_fact"])
        self.assertIn("UNVERIFIED", res["verification_warning"])
        item_id = res["item"]["id"]
        self.assertEqual(sorted(res["item"]["tags"]), ["draft", "system"])
        self.assertEqual(res["item"]["provenance"]["origin_ref"], "https://example.org/note-1")
        self.assertEqual(len(res["item"]["sources"]), 1)

        with self.assertRaises(UnverifiedKnowledgeError):
            self.service.require_confirmed_fact(item_id)
        self.assertIn("[NOT CONFIRMED", self.service.format_statement(item_id))
        self.assertEqual(self.service.get_confirmed_facts()["confirmed_facts"], [])

    def test_verification_confidence_and_statement(self) -> None:
        item_id = self.service.create_knowledge(
            title="Verified parameter", content="Config file is config/engine.json", provenance=_provenance()
        )["item"]["id"]
        with self.assertRaises(ValueError):
            self.service.verify_knowledge(item_id, "verified", verified_by="")
        # Verified but low confidence is still not presented as confirmed fact
        low = self.service.verify_knowledge(item_id, "verified", confidence=0.4, verified_by="reviewer-a")
        self.assertFalse(low["item"]["is_confirmed_fact"])
        self.assertIsNotNone(low["item"]["verification_warning"])

        ok = self.service.verify_knowledge(
            item_id, "verified", confidence=0.92, verified_by="reviewer-a", note="checked file on disk"
        )
        self.assertTrue(ok["ok"])
        self.assertTrue(ok["item"]["is_confirmed_fact"])
        self.assertIsNone(ok["item"]["verification_warning"])
        self.assertEqual(self.service.require_confirmed_fact(item_id)["id"], item_id)
        self.assertTrue(self.service.format_statement(item_id).startswith("[VERIFIED"))
        self.assertEqual(len(self.service.get_confirmed_facts()["confirmed_facts"]), 1)

        contradicted = self.service.verify_knowledge(item_id, "contradicted", confidence=0.2, verified_by="reviewer-b")
        self.assertFalse(contradicted["item"]["is_confirmed_fact"])
        self.assertIn("CONTRADICTED", contradicted["item"]["verification_warning"])

    def test_edit_delete_history_categories_tags_sources_relationships(self) -> None:
        a = self.service.create_knowledge(
            title="SQLite basics", content="SQLite is embedded.", provenance=_provenance("ref:a"),
            category="docs", tags=["db", "sqlite"],
        )["item"]
        b = self.service.create_knowledge(
            title="FTS5 indexing", content="FTS5 enables ranked full-text search.", provenance=_provenance("ref:b"),
            category="code", tags=["fts", "search"],
        )["item"]
        a_id, b_id = a["id"], b["id"]

        src = self.service.add_source(a_id, {"title": "SQLite docs", "url": "https://sqlite.org", "citation": "§1"})
        self.assertTrue(src["ok"])
        self.assertEqual(len(self.service.get_knowledge(a_id)["sources"]), 2)

        rel = self.service.add_relationship(a_id, b_id, "relates_to", "both cover SQLite")
        self.assertTrue(rel["ok"])
        self.assertEqual(len(self.service.get_relationships(a_id)["items"]), 1)
        self.assertEqual(len(self.service.get_relationships(b_id)["items"]), 1)
        self.assertFalse(self.service.add_relationship(a_id, a_id, "relates_to")["ok"])
        self.assertFalse(self.service.add_relationship(a_id, 99999, "relates_to")["ok"])
        self.assertTrue(self.service.remove_relationship(a_id, rel["relationship"]["relationship_id"])["ok"])

        edited = self.service.update_knowledge(a_id, content="SQLite is an embedded relational database.", actor="editor-1")
        self.assertTrue(edited["ok"])
        self.assertEqual(edited["item"]["revision"], 2)
        self.assertTrue(edited["item"]["is_confirmed_fact"] is False)
        hist = self.service.get_history(item_id=a_id)["items"]
        actions = [h["action"] for h in hist]
        self.assertIn("created", actions)
        self.assertIn("updated", actions)
        self.assertIn("superseded_by_update", actions)

        cats = {c["category"] for c in self.service.store.categories()}
        self.assertIn("docs", cats)
        self.assertIn("code", cats)
        self.assertEqual(len(self.service.list_knowledge(tag="db")["items"]), 1)
        self.assertEqual(len(self.service.list_knowledge(category="code")["items"]), 1)

        self.assertTrue(self.service.delete_knowledge(a_id)["ok"])
        self.assertIsNone(self.service.get_knowledge(a_id))
        # History snapshots survive deletion
        self.assertTrue(any(h["action"] == "deleted" for h in self.service.get_history(item_id=a_id)["items"]))


class TestSearchDuplicatesExportAndBackup(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        cfg = VaultConfig(
            base_dir=self.tmp.name,
            db_path=str(Path(self.tmp.name) / "vault.db"),
            backup_dir=str(Path(self.tmp.name) / "backups"),
        )
        self.service = KnowledgeVaultService(config=cfg)

    def tearDown(self) -> None:
        self.service.close()
        self.tmp.cleanup()

    def test_full_text_search_and_like_fallback(self) -> None:
        self.service.create_knowledge(title="Neural scheduler", content="Bounded worker pool for background tasks.", provenance=_provenance("r1"), tags=["scheduler"])
        self.service.create_knowledge(title="GraphQL API", content="Query language for web endpoints.", provenance=_provenance("r2"), tags=["api"])
        res = self.service.search_knowledge("worker pool")
        self.assertEqual(len(res["items"]), 1)
        self.assertEqual(res["items"][0]["title"], "Neural scheduler")
        self.assertIn(res["search_mode"], ("fts5", "like"))

        # FTS syntax characters must never raise an error
        weird = self.service.search_knowledge('"worker" OR * AND NOT :')
        self.assertTrue(weird["ok"])

        # Force LIKE fallback path explicitly
        self.service.store.fts_enabled = False
        try:
            fallback = self.service.search_knowledge("worker")
            self.assertEqual(fallback["search_mode"], "like")
            self.assertEqual(len(fallback["items"]), 1)
        finally:
            self.service.store.fts_enabled = bool(self.service.store.migration_manager.fts_enabled)

    def test_exact_and_similar_duplicate_detection(self) -> None:
        first = self.service.create_knowledge(
            title="Duplicate Target", content="Identical knowledge body for comparison across the vault.", provenance=_provenance("r1")
        )
        second = self.service.create_knowledge(
            title="  duplicate   target ", content="identical KNOWLEDGE body for comparison across the vault.", provenance=_provenance("r2")
        )
        self.assertTrue(first["ok"] and not first["duplicate"])
        self.assertTrue(second["ok"] and second["duplicate"])
        self.assertEqual(first["item"]["id"], second["item"]["id"])
        self.assertEqual(self.service.store.stats()["total_items"], 1)

        similar = self.service.create_knowledge(
            title="Duplicate Target", content="Identical knowledge body for comparison across the vault now.",
            provenance=_provenance("r3"),
        )
        self.assertTrue(similar["ok"])
        self.assertNotEqual(similar["item"]["id"], first["item"]["id"])
        self.assertTrue(any(m["match_type"] == "similar" for m in similar["similar_duplicates"]))

        detected = self.service.detect_duplicates(item_id=similar["item"]["id"])
        self.assertTrue(any(m["item_id"] == first["item"]["id"] for m in detected["matches"]))

    def test_export_markdown_backup_and_reader_ingest(self) -> None:
        created = self.service.create_knowledge(
            title="Exportable item", content="Full provenance must be exported.", provenance=_provenance("ref:export"),
            tags=["export"], confidence=0.4,
        )
        self.assertFalse(created["is_confirmed_fact"])

        exported = self.service.export("json")
        self.assertEqual(exported["data"]["format"], "darck_knowledge_vault_export")
        self.assertIn("must not be presented as confirmed facts", exported["data"]["disclaimer"])
        self.assertEqual(len(exported["data"]["items"]), 1)
        self.assertFalse(exported["data"]["items"][0]["is_confirmed_fact"])
        self.assertEqual(exported["data"]["items"][0]["provenance"]["origin_ref"], "ref:export")

        md = self.service.export("markdown")["markdown"]
        self.assertIn("UNVERIFIED", md)
        self.assertIn("**Confirmed fact:** NO", md)
        self.assertIn("ref:export", md)

        path = self.service.backup()
        self.assertTrue(path.exists())
        conn = sqlite3.connect(str(path))
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM kv_knowledge").fetchone()[0], 1)
        finally:
            conn.close()

        ingested = self.service.ingest_reader_document({
            "doc_id": 42,
            "title": "Example PDF",
            "classification": "docs",
            "source_ref": "file:example.pdf",
            "source_url": "https://example.org/example.pdf",
            "summary": "A summarized document.",
            "keywords": ["pdf", "summary"],
            "facts": [{"statement": "Extracted fact one.", "source_ref": "file:example.pdf#p1", "page_number": 1}],
        })
        self.assertTrue(ingested["ok"])
        self.assertEqual(len(ingested["items"]), 2)
        for item in ingested["items"]:
            self.assertEqual(item["verification_status"], "unverified")
            self.assertEqual(item["provenance"]["origin_type"], "deep_reader")
            self.assertFalse(item["is_confirmed_fact"])
        with self.assertRaises(ValueError):
            self.service.export("xml")


class TestFlaskApiAndEngineIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = CoreConfig(
            base_dir=self.tmp.name,
            log_file=str(Path(self.tmp.name) / "engine.jsonl"),
            health_check_interval_s=30.0,
        )
        self.engine = NeuralCoreEngine(config=self.cfg)
        self.app = create_app(engine=self.engine, auto_start=True)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.engine.shutdown()
        self.tmp.cleanup()

    def test_dashboard_uses_real_database_records(self) -> None:
        self.engine.knowledge_vault.create_knowledge(
            title="Live database entry", content="Rendered from SQLite.", provenance=_provenance("ref:live"),
        )
        resp = self.client.get("/knowledge-vault")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Live database entry", html)
        self.assertNotIn("Illustrative Preview", html)
        self.assertNotIn("Searchable mock archive", html)
        self.assertIn("Epistemic policy", html)

    def test_full_api_lifecycle_and_errors(self) -> None:
        status = self.client.get("/api/vault/status").get_json()
        self.assertTrue(status["operational"])
        self.assertTrue(status["provenance_required"])

        bad = self.client.post("/api/vault/knowledge", json={"title": "Bad", "content": "No provenance"})
        self.assertEqual(bad.status_code, 400)

        created_resp = self.client.post("/api/vault/knowledge", json={
            "title": "API entry", "content": "Created via REST API.",
            "provenance": _provenance("ref:api"),
            "category": "docs", "tags": ["api", "vault"], "confidence": 0.45,
        })
        self.assertEqual(created_resp.status_code, 201)
        created = created_resp.get_json()
        item_id = created["item"]["id"]
        self.assertFalse(created["is_confirmed_fact"])

        dup = self.client.post("/api/vault/knowledge", json={
            "title": "API entry", "content": "Created via REST API.", "provenance": _provenance("ref:api2"),
        })
        self.assertEqual(dup.status_code, 200)
        self.assertTrue(dup.get_json()["duplicate"])

        listed = self.client.get("/api/vault/knowledge?q=REST&category=docs").get_json()
        self.assertEqual(len(listed["items"]), 1)
        self.assertEqual(listed["items"][0]["id"], item_id)

        patched = self.client.patch(f"/api/vault/knowledge/{item_id}", json={"summary": "Updated summary"})
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.get_json()["item"]["revision"], 2)

        verified = self.client.post(f"/api/vault/knowledge/{item_id}/verify", json={
            "status": "verified", "confidence": 0.9, "verified_by": "operator-1",
        }).get_json()
        self.assertTrue(verified["item"]["is_confirmed_fact"])
        facts = self.client.get("/api/vault/facts").get_json()["confirmed_facts"]
        self.assertEqual(len(facts), 1)

        other = self.client.post("/api/vault/knowledge", json={
            "title": "Second item", "content": "For relationship testing.", "provenance": _provenance("ref:other"),
        }).get_json()["item"]
        rel = self.client.post(f"/api/vault/knowledge/{item_id}/relationships", json={
            "target_id": other["id"], "relation_type": "supports",
        })
        self.assertEqual(rel.status_code, 201)
        source = self.client.post(f"/api/vault/knowledge/{item_id}/sources", json={"title": "Manual citation"})
        self.assertEqual(source.status_code, 201)

        self.assertEqual(self.client.get("/api/vault/history").status_code, 200)
        self.assertEqual(self.client.get(f"/api/vault/knowledge/{item_id}/history").status_code, 200)
        self.assertEqual(self.client.get("/api/vault/duplicates").status_code, 200)
        self.assertEqual(self.client.get("/api/vault/export?format=json").status_code, 200)
        self.assertEqual(self.client.get("/api/vault/export?format=markdown&download=1").status_code, 200)
        self.assertEqual(self.client.post("/api/vault/backup").status_code, 201)

        self.assertEqual(self.client.delete(f"/api/vault/knowledge/{item_id}/sources/{source.get_json()['source']['source_id']}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/vault/knowledge/{item_id}/relationships/{rel.get_json()['relationship']['relationship_id']}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/vault/knowledge/{item_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/vault/knowledge/{item_id}").status_code, 404)
        self.assertEqual(self.client.post("/api/vault/knowledge/9999/verify", json={"status": "reviewed"}).status_code, 404)

    def test_reader_import_api(self) -> None:
        reader = self.engine.deep_reader
        doc = reader.vault.save_document(__import__("deep_reader.models", fromlist=["AnalyzedDocument"]).AnalyzedDocument(
            title="Imported Note",
            original_filename="note.txt",
            file_format="txt",
            source_url="https://example.org/note.txt",
            source_ref="file:note.txt",
            content_hash="testhash123",
            classification="notes",
            language="en",
            language_confidence=0.9,
            summary="Imported document summary.",
            summary_provider="test",
            keywords=["import"],
            topics=["general"],
            facts=[],
            char_count=30,
            word_count=5,
            page_count=None,
            file_size_bytes=30,
            excerpt="Imported document summary.",
        ))[1]
        resp = self.client.post(f"/api/vault/import/reader/{doc.doc_id}")
        self.assertEqual(resp.status_code, 201)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertGreaterEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["verification_status"], "unverified")
        self.assertEqual(self.client.post("/api/vault/import/reader/9999").status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
