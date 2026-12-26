# MODULE_DEPENDENCIES — DARCK NEURAL CORE

**Date:** 2026-12-25
**Phase:** 00 — Project Audit and Backup

---

## Module Dependency Graph

```
structured_logger ──┐
event_bus ──────────┤
task_scheduler ─────┤──► health_monitor
                    │
                    ├──► web_hunter (Phase 03) — deps: structured_logger, event_bus
                    ├──► deep_reader (Phase 04) — deps: structured_logger, event_bus, knowledge_vault
                    ├──► knowledge_vault (Phase 05) — deps: structured_logger, event_bus
                    ├──► shadow_memory (Phase 06) — deps: structured_logger, event_bus
                    ├──► auto_learn (Phase 07) — deps: structured_logger, event_bus, web_hunter, deep_reader, knowledge_vault
                    ├──► dark_shield (Phase 09) — deps: structured_logger, event_bus
                    ├──► code_intelligence (Phase 08) — deps: structured_logger, event_bus
                    ├──► dark_evolution (Phase 10) — deps: structured_logger, event_bus
                    ├──► ascension_chat (Phase 11) — deps: structured_logger, event_bus, knowledge_vault, shadow_memory, dark_shield, code_intelligence, dark_evolution, web_hunter, deep_reader
                    ├──► oracle_engine (Phase 12) — deps: structured_logger, event_bus, knowledge_vault, shadow_memory
                    ├──► ghost_agent (Phase 13) — deps: structured_logger, event_bus, code_intelligence, web_hunter, deep_reader
                    ├──► simulation_engine (Phase 14) — deps: structured_logger, event_bus, oracle_engine
                    └──► multi_model_intelligence (Phase 15) — deps: structured_logger, event_bus
```

## Module Status Legend

- **OPERATIONAL** — Implemented, tested, and verified
- **PARTIALLY OPERATIONAL** — Implemented with known limitations
- **PLANNED** — Not yet implemented

## Module Details

### Core Modules (Phase 02)

| Module | Phase | Status | Dependencies | Storage | Tests |
|--------|-------|--------|-------------|---------|-------|
| structured_logger | 02 | OPERATIONAL | (none) | No | Yes |
| event_bus | 02 | OPERATIONAL | (none) | No | Yes |
| task_scheduler | 02 | OPERATIONAL | (none) | No | Yes |
| health_monitor | 02 | OPERATIONAL | (none) | No | Yes |

### Feature Modules

| Module | Phase | Status | Dependencies | Storage | Tests |
|--------|-------|--------|-------------|---------|-------|
| web_hunter | 03 | OPERATIONAL | structured_logger, event_bus | Yes (web_hunter.db) | Yes |
| deep_reader | 04 | OPERATIONAL | structured_logger, event_bus, knowledge_vault | No | Yes |
| knowledge_vault | 05 | OPERATIONAL | structured_logger, event_bus | Yes (knowledge_vault.db) | Yes |
| shadow_memory | 06 | OPERATIONAL | structured_logger, event_bus | Yes (shadow_memory.db) | Yes |
| auto_learn | 07 | OPERATIONAL | structured_logger, event_bus, web_hunter, deep_reader, knowledge_vault | Yes (auto_learn.db) | Yes |
| code_intelligence | 08 | OPERATIONAL | structured_logger, event_bus | Yes (code_intelligence.db) | Yes |
| dark_shield | 09 | OPERATIONAL | structured_logger, event_bus | Yes (dark_shield.db) | Yes |
| dark_evolution | 10 | OPERATIONAL | structured_logger, event_bus | Yes (dark_evolution.db) | Yes |
| ascension_chat | 11 | OPERATIONAL | structured_logger, event_bus, knowledge_vault, shadow_memory, dark_shield, code_intelligence, dark_evolution, web_hunter, deep_reader | Yes (ascension_chat.db) | Yes |
| oracle_engine | 12 | OPERATIONAL | structured_logger, event_bus, knowledge_vault, shadow_memory | Yes (decisions.db) | Yes |
| ghost_agent | 13 | OPERATIONAL | structured_logger, event_bus, code_intelligence, web_hunter, deep_reader | Yes (ghost.db) | Yes |
| simulation_engine | 14 | OPERATIONAL | structured_logger, event_bus, oracle_engine | Yes (simulation_engine.db) | Yes |
| multi_model_intelligence | 15 | OPERATIONAL | structured_logger, event_bus | No | Yes |

### Planned / Unimplemented Modules

None — all 17 modules are OPERATIONAL. No planned_unavailable_descriptors() remain.

## Inter-Module Communication

1. **EventBus** — async pub/sub for module events (e.g., `module.started`, `engine.started`)
2. **Direct service calls** — engine properties expose active services (e.g., `engine.oracle_engine`)
3. **Dependency lambdas** — modules receive dependencies at startup via callable lambdas
4. **REST API** — Flask endpoints expose module functionality to frontend

## Circular Dependency Check

No circular dependencies detected. The dependency graph is a DAG (directed acyclic graph).
All dependencies are resolved in topological order during startup.