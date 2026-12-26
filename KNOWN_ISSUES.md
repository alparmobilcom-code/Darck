# KNOWN_ISSUES — DARCK NEURAL CORE

**Date:** 2026-12-25
**Phase:** 00 — Project Audit and Backup

---

## Known Issues

### 1. Voice Interface — PLANNED (not implemented)
- **Status:** PLANNED
- **Description:** No dedicated voice interface module exists. Voice capabilities are embedded within Ascension Chat as text-based interaction only. Speech recognition (STT) and text-to-speech (TTS) are not implemented.
- **Impact:** Users cannot interact via voice.
- **Resolution:** Requires a dedicated Voice Interface module (Phase 09) with STT/TTS integration.

### 2. Vision Intelligence — PLANNED (not implemented)
- **Status:** PLANNED
- **Description:** No dedicated vision intelligence module exists. Image analysis, screenshot understanding, and document visual analysis are not implemented. A planned slot was registered as unavailable in earlier phases.
- **Impact:** Users cannot analyze images or screenshots.
- **Resolution:** Requires a dedicated Vision Intelligence module (Phase 09) with multimodal model integration.

### 3. Multi-Model Intelligence Frontend — PARTIALLY OPERATIONAL
- **Status:** PARTIALLY OPERATIONAL
- **Description:** Backend service and API endpoints are fully implemented and tested (21 tests). No frontend template or JS file exists for the Multi-Model Intelligence module.
- **Impact:** Users cannot interact with multi-model routing via the web UI.
- **Resolution:** Create `templates/multi_model_intelligence.html` and `static/js/multi-model-intelligence.js`.

### 4. Authentication/Authorization — PARTIALLY OPERATIONAL
- **Status:** PARTIALLY OPERATIONAL
- **Description:** No authentication or authorization layer on Flask endpoints. All API endpoints are publicly accessible.
- **Impact:** Security risk in multi-user or networked deployments.
- **Resolution:** Add auth middleware (Dark Shield can be extended).

### 5. API Key Storage — PARTIALLY OPERATIONAL
- **Status:** PARTIALLY OPERATIONAL
- **Description:** API keys are stored in plaintext in config JSON files (e.g., `openrouter_api_key` in `config/multi_model_intelligence.json`).
- **Impact:** Credentials exposed if config files are shared.
- **Resolution:** Implement opaque references or environment-variable-only storage.

### 6. CORS Configuration — PARTIALLY OPERATIONAL
- **Status:** PARTIALLY OPERATIONAL
- **Description:** No CORS configuration on Flask application.
- **Impact:** Cross-origin requests may fail or be unrestricted.
- **Resolution:** Add Flask-CORS with appropriate origin restrictions.

### 7. No Caching Layer — PARTIALLY OPERATIONAL
- **Status:** PARTIALLY OPERATIONAL
- **Description:** No caching layer for repeated queries or static assets.
- **Impact:** Performance may degrade under load.
- **Resolution:** Add in-memory cache for frequently accessed data.

### 8. SQLite Connection Management — PARTIALLY OPERATIONAL
- **Status:** PARTIALLY OPERATIONAL
- **Description:** Per-thread SQLite connections without pooling. May cause issues under high concurrency.
- **Impact:** Potential connection exhaustion under heavy load.
- **Resolution:** Implement connection pooling or WAL-mode optimization.

### 9. Test Coverage Gaps
- **Status:** PARTIALLY OPERATIONAL
- **Description:** Some modules (deep_reader, auto_learn) have limited dedicated test coverage. Integration tests exist but unit test depth varies.
- **Impact:** Edge cases may not be caught.
- **Resolution:** Expand test suites for all modules.

### 10. Duplicate simulation_engine Property in engine.py
- **Status:** PARTIALLY OPERATIONAL
- **Description:** The `simulation_engine` property is defined twice in `core/engine.py` (lines ~241 and ~253). Python uses the last definition, so functionality is unaffected, but this is a code quality issue.
- **Impact:** Minor code quality issue; no functional impact.
- **Resolution:** Remove the duplicate property definition.