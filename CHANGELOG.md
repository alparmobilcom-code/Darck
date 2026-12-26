# CHANGELOG — DARCK NEURAL CORE

**Date:** 2026-12-25
**Phase:** 00 — Project Audit and Backup

---

## [Phase 15] — 2026-12-25 — Multi-Model Intelligence (commit 09c3902)

### Added
- `multi_model_intelligence/` module — provider-agnostic model routing
  - `models.py` — MultiModelConfig, ModelCapabilityRegistry, UsageTracker, enums
  - `adapters.py` — OpenRouterAdapter, DirectAdapter, OllamaAdapter, TextModelAdapter, VisionModelAdapter
  - `service.py` — routing with free-only default, paid gating, free fallback
  - `module.py` — BaseModule adapter (deps: structured_logger, event_bus)
  - `__init__.py` — package exports
- `config/multi_model_intelligence.json` — default_policy: free_only, allow_paid_models: false
- `tests/test_multi_model_intelligence.py` — 21 tests
- Wired into `core/engine.py` via `multi_model_intelligence` property

### Changed
- `core/engine.py` — registered MultiModelIntelligenceModule, added property
- `tests/test_engine.py` — operational count 16 → 17, added Phase 15 integration assertions

## [Phase 14] — 2026-12-25 — Simulation Engine (commit 3faf571)

### Added
- `simulation_engine/` module — scenario modeling, outcome comparison, risk analysis
  - `models.py` — Scenario, Outcome, SimulationRun, SimulationReport, SimulationConfig
  - `storage.py` — WAL SQLite with indexes
  - `service.py` — CRUD, compare, risk, run lifecycle, reports, oracle consult
  - `module.py` — BaseModule adapter (deps: structured_logger, event_bus, oracle_engine)
- `config/simulation_engine.json`
- `templates/simulation_engine.html` — dedicated UI workspace
- `static/js/simulation-engine.js` — live dashboard JS
- `tests/test_simulation_engine.py` — 17 tests
- Wired into `core/engine.py` via `simulation_engine` property

### Changed
- `core/engine.py` — registered SimulationEngineModule, added property
- `app.py` — added _require_simulation helper + 15 API endpoints
- `tests/test_engine.py` — operational count 15 → 16, added Phase 14 integration assertions

## [Phase 13] — Ghost Agent (commit 9a5ddc9)

### Added
- `ghost_agent/` module — supervised workflow/agent layer
- `templates/ghost_agent.html`, `static/js/ghost-agent.js`
- `tests/test_ghost_agent.py`

## [Phase 12] — Oracle Engine

### Added
- `oracle_engine/` module — cognitive analyzer, decision support
- `tests/test_oracle_engine.py`

## [Phase 11] — Ascension Chat

### Added
- `ascension_chat/` module — full chat system with multi-provider LLM
- `templates/ascension_chat.html`, `static/css/ascension-chat.css`

## [Phase 10] — Dark Evolution

### Added
- `dark_evolution/` module — read-only self-analysis, patch proposals, approval-gated
- `tests/test_dark_evolution.py`

## [Phase 09] — Dark Shield

### Added
- `dark_shield/` module — guardrails, rate limiting, input validation

## [Phase 08] — Code Intelligence

### Added
- `code_intelligence/` module — static analysis, change governance

## [Phase 07] — Auto Learn

### Added
- `auto_learn/` module — public-source research scheduler
- `tests/test_auto_learn.py`

## [Phase 06] — Shadow Memory

### Added
- `shadow_memory/` module — conversation/context memory
- `tests/test_shadow_memory.py`

## [Phase 05] — Knowledge Vault

### Added
- `knowledge_vault/` module — persistent knowledge storage
- `tests/test_knowledge_vault.py`

## [Phase 04] — Deep Reader

### Added
- `deep_reader/` module — document analysis, summarization

## [Phase 03] — Web Hunter

### Added
- `web_hunter/` module — HTTP fetching, content extraction, robots.txt
- `tests/test_web_hunter.py`

## [Phase 02] — Core Engine

### Added
- `core/` — NeuralCoreEngine, ModuleRegistry, EventBus, TaskScheduler, StructuredLogger, HealthMonitor, CoreConfig, interfaces
- `tests/test_engine.py`

## [Phase 00] — Project Audit and Backup

### Added
- PROJECT_AUDIT.md, SYSTEM_ARCHITECTURE.md, DEVELOPMENT_ROADMAP.md
- MODULE_DEPENDENCIES.md, DEVELOPMENT_LOG.md, DEVELOPMENT_STATE.md
- TEST_REPORT.md, KNOWN_ISSUES.md, CHANGELOG.md
- Backup: data/backups/phase00/