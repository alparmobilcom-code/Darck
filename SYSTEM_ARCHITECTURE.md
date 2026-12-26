# SYSTEM ARCHITECTURE — DARCK NEURAL CORE

**Date:** 2026-12-25
**Phase:** 00 — Project Audit and Backup

---

## 1. Architecture Overview

DARCK NEURAL CORE is a modular AI platform built on a central engine orchestrator
(NeuralCoreEngine) that manages module lifecycle, dependency-ordered startup/shutdown,
event bus, task scheduling, health monitoring, and structured logging.

## 2. Core Layer (`core/`)

| Component | File | Responsibility |
|-----------|------|----------------|
| NeuralCoreEngine | `core/engine.py` | Central orchestrator; module registration, startup/shutdown, status |
| ModuleRegistry | `core/registry.py` | Thread-safe module lifecycle, recovery, health checks |
| ModuleContext | `core/interfaces.py` | Runtime service injection (config, event_bus, logger, scheduler) |
| EventBus | `core/event_bus.py` | Pub/sub with history, wildcard topics |
| StructuredLogger | `core/logging_system.py` | JSONL logging with rotation and query |
| TaskScheduler | `core/scheduler.py` | Oneshot and interval task execution |
| HealthMonitor | `core/health.py` | Host metrics (CPU, memory, disk), uptime |
| CoreConfig | `core/config.py` | JSON + env config with validation |

## 3. Module Layer

Each module follows a consistent pattern:
- `models.py` — data models, config, enums, validation
- `service.py` — business logic (thread-safe where needed)
- `module.py` — BaseModule adapter for ModuleRegistry lifecycle
- `storage.py` — SQLite persistence (WAL mode) where applicable
- `__init__.py` — package exports

Modules communicate through:
- EventBus (pub/sub events)
- Direct service calls via engine properties (e.g., `engine.oracle_engine`)
- Dependency injection via `dependencies` lambda in module constructors

## 4. Module Dependency Graph

```
structured_logger ──┐
event_bus ──────────┤
task_scheduler ─────┤──► health_monitor
                    │
                    ├──► web_hunter (Phase 03)
                    ├──► deep_reader (Phase 04) ──► knowledge_vault
                    ├──► knowledge_vault (Phase 05)
                    ├──► shadow_memory (Phase 06)
                    ├──► auto_learn (Phase 07) ──► web_hunter, deep_reader, knowledge_vault
                    ├──► dark_shield (Phase 09)
                    ├──► code_intelligence (Phase 08)
                    ├──► dark_evolution (Phase 10)
                    ├──► ascension_chat (Phase 11) ──► vault, memory, dark_shield, code_intelligence, dark_evolution, web_hunter, deep_reader
                    ├──► oracle_engine (Phase 12) ──► registry, vault, memory
                    ├──► ghost_agent (Phase 13) ──► code_intelligence, web_hunter, deep_reader
                    ├──► simulation_engine (Phase 14) ──► oracle_engine
                    └──► multi_model_intelligence (Phase 15) ──► (none)
```

## 5. Frontend Layer

- Flask (`app.py`) — routes, API endpoints, template rendering
- Jinja2 templates (`templates/`) — 17 module pages + base + components
- Static assets (`static/`) — CSS, JS, images
- Each module page has a dedicated JS file in `static/js/`

## 6. Data Layer

- SQLite databases per module in `data/` directory
- WAL mode for concurrent read/write safety
- Per-module DB files (e.g., `data/simulation_engine.db`)
- Backups in `data/backups/`

## 7. Configuration Layer

- `config/engine.json` — core engine config
- `config/<module>.json` — per-module config (18 files)
- Environment variables: `DNC_*` prefix overrides
- JSON config files are optional (defaults used if missing)

## 8. Communication Patterns

1. **EventBus** — async pub/sub for module events (e.g., `module.started`, `engine.started`)
2. **Direct service calls** — engine properties expose active services (e.g., `engine.oracle_engine`)
3. **Dependency lambdas** — modules receive dependencies at startup via callable lambdas
4. **REST API** — Flask endpoints expose module functionality to frontend

## 9. Security Architecture (Current)

- Dark Shield provides guardrails (rate limiting, input validation)
- No authentication/authorization layer on Flask endpoints
- API keys stored in config JSON (plaintext — should use opaque references)
- No CORS configuration
- No input sanitization middleware

## 10. Performance Characteristics

- max_workers=2 (tuned for 4 GB RAM)
- SQLite WAL mode for storage modules
- Per-thread database connections
- No caching layer
- JSONL logging with rotation (2 MB per file, 3 backups)
