# DARCK ASCENSION

Master Control Center for the DARCK Neural Core platform — a modular AI
orchestration environment optimized for Windows 10/11 with 4 GB RAM.

## What is DARCK ASCENSION?

DARCK ASCENSION is a modular AI platform built on a central engine orchestrator
(NeuralCoreEngine, Phase 02). It manages module lifecycle, task scheduling,
event bus, health monitoring, structured logging, configuration, and graceful
shutdown — all without heavy dependencies like psutil.

## Project Structure

```
C:\Darck_neural_core\
├── app.py                      Flask application & entry point
├── config/engine.json          Engine configuration (app_name, host, port, ...)
├── .env.example                Environment variable template (copy to .env)
├── requirements.txt            Python dependencies
├── install.bat                 Windows install: venv + deps + .env
├── start.bat                   Windows startup: activate venv + run app.py
├── stop.bat                    Windows stop: kill server on port 5000
├── DB_INIT.md                  Database initialization notes
├── core/                       Phase 02 engine (config, engine, registry, ...)
├── static/                     CSS, JS, images
├── templates/                  Jinja2 HTML views
├── tests/                      Unit test suite
├── data/                       SQLite databases (gitignored)
├── logs/                       Structured JSONL logs (gitignored)
└── .gitignore                  Git ignore rules
```

## Quick Start (Windows 10/11)

1. **Install:**
   ```
   install.bat
   ```

2. **Start:**
   ```
   start.bat
   ```
   Open http://127.0.0.1:5000 in your browser.

3. **Stop:**
   ```
   stop.bat
   ```

## Configuration

Edit `.env` (created from `.env.example` by `install.bat`) to adjust:
- `DNC_HOST` / `DNC_PORT` — bind address
- `DNC_MAX_WORKERS` — scheduler workers (recommended: 2 for 4 GB RAM)
- `DNC_LOW_MEM_MB` — low-memory warning threshold
- `DNC_DISABLED_MODULES` — comma-separated module names to disable

## Low-RAM Mode

The UI includes a Low-Power Mode toggle (topbar "Balanced" button) that
disables glass blur, ambient grid, glows, and heavy canvas motion for 4 GB RAM
machines. The engine itself uses stdlib-only health monitoring
(`ctypes` on Windows) with no `psutil` dependency.

## Modules

All modules are registered honestly — implemented modules run live, and
planned/unimplemented modules are marked UNAVAILABLE. Use the Neural Core view
(`/neural-core`) to start, stop, restart, enable, or disable individual modules
via the live API (`/api/engine/modules/<name>/*`).

## Testing

```
python -m unittest discover -s tests -p "test_*.py"
```

## License

Internal project — DARCK ASCENSION.
