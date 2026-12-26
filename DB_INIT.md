# DARCK ASCENSION — Database Initialization Notes

The DARCK ASCENSION engine uses SQLite databases stored under `data/` for
persistent module state. Each module that requires persistence creates and
manages its own SQLite file automatically on first run.

## Database Locations

| Module | Database File | Purpose |
|--------|--------------|---------|
| Dark Shield | `data/dark_shield.db` | Security policy & guardrail state |
| Dark Evolution | `data/dark_evolution.db` | Self-improvement proposals & history |
| Oracle Engine | `data/oracle_engine.db` | Cognitive decisions |
| Simulation Engine | `data/simulation_engine.db` | Scenarios, outcomes, runs, reports |
| Multi-Model Intelligence | `data/multi_model_intelligence.db` | Model usage & routing records |
| Cognitive Architect | `data/cognitive_architect.db` | Cognitive architecture state |
| Continuous Evaluation | `data/continuous_evaluation.db` | Evaluation results |
| Dark Autonomy | `data/dark_autonomy.db` | Ghost agent workflows |
| Dark Dev Studio | `data/dark_dev_studio.db` | Code proposals & reports |
| Dark Digital Twin | `data/dark_digital_twin.db` | Digital twin state |
| Dark Omniscience | `data/dark_omniscience.db` | Web intel captures |
| Dark Personality Core | `data/dark_personality_core.db` | Personality state |
| Dark Reality Engine | `data/dark_reality_engine.db` | Simulation reality state |
| Dark Voice & Vision | `data/vision_intelligence.db` | Vision intelligence state |
| Ghost Agent | `data/ghost_agent/` | Agent task documents |
| Knowledge Vault | (file-based) | Knowledge archive |
| Shadow Memory | (file-based) | Memory traces |
| Auto Learn | (file-based) | Learning schedules |
| Deep Reader | (file-based) | Extracted documents |
| Code Intelligence | (file-based) | Static analysis results |
| Web Hunter | (file-based) | Source watchlist |

## Initialization

Databases are initialized lazily — the first time a module starts, it creates
its SQLite file and schema automatically. No manual `CREATE TABLE` steps are
required.

To reset all module state, stop the server (`stop.bat`) and delete the `.db`
files under `data/`, then restart with `start.bat`.

## Backup-Protected Files

Do not commit or back up `data/dark_shield.db` — it contains security state
that should remain local to each installation.
