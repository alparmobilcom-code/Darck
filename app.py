"""
DARCK ASCENSION — Flask Application & Phase 02 Neural Core Engine Integration
Preserves all Phase 01 frontend views and wires real NeuralCoreEngine telemetry & controls.
"""

from __future__ import annotations

import atexit
import json
import os
import signal
import sys
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request, send_file

from ascension_chat.providers import ProviderError
from core import NeuralCoreEngine, load_config, save_config
from dark_evolution.models import MANDATORY_PROTECTED_PATTERNS, ProtectedPathError


def create_app(engine: Optional[NeuralCoreEngine] = None, auto_start: bool = True) -> Flask:
    """Create and configure the Flask app bound to a NeuralCoreEngine instance."""
    app = Flask(__name__)

    # Load .env on startup so DNC_OPENROUTER_API_KEY / OPENROUTER_API_KEY etc. are
    # available to the engine, chat service, and model availability checks.
    load_dotenv()

    if engine is None:
        cfg = load_config()
        engine = NeuralCoreEngine(config=cfg)

    if auto_start and not engine.is_running:
        engine.start()

    app.extensions["neural_engine"] = engine

    @app.context_processor
    def inject_engine_summary():
        status = engine.get_status()
        return {
            "engine_summary": status["engine"],
            "engine_health": status["health"],
            "engine_module_counts": status["modules"]["summary"],
        }

    # ------------------------------------------------------------------
    # Phase 01 Preserved Frontend Views (12 navigable pages)
    # ------------------------------------------------------------------

    @app.route("/")
    def overview():
        return render_template(
            "overview.html",
            active_page="overview",
            page_title="OVERVIEW",
            engine_status=engine.get_status(),
        )

    @app.route("/neural-core")
    def neural_core():
        return render_template(
            "neural_core.html",
            active_page="neural_core",
            page_title="NEURAL CORE",
            engine_status=engine.get_status(),
        )

    @app.route("/web-hunter")
    def web_hunter():
        hunter = engine.web_hunter
        return render_template(
            "web_hunter.html",
            active_page="web_hunter",
            page_title="WEB HUNTER",
            hunter_status=hunter.status() if hunter is not None else None,
        )

    @app.route("/knowledge-vault")
    def knowledge_vault():
        vault = engine.knowledge_vault
        view = vault.status() if vault is not None else {
            "operational": False,
            "stats": {},
            "categories": [],
            "tags": [],
        }
        items = vault.list_knowledge(limit=80)["items"] if vault is not None else []
        return render_template(
            "knowledge_vault.html",
            active_page="knowledge_vault",
            page_title="KNOWLEDGE VAULT",
            vault_status=view,
            vault_items=items,
        )

    @app.route("/shadow-memory")
    def shadow_memory():
        memory = engine.shadow_memory
        view = memory.status() if memory is not None else {
            "operational": False,
            "stats": {},
            "categories": [],
            "projects": [],
        }
        items = memory.list_memories(limit=80)["items"] if memory is not None else []
        return render_template(
            "shadow_memory.html",
            active_page="shadow_memory",
            page_title="SHADOW MEMORY",
            memory_status=view,
            memory_items=items,
        )

    @app.route("/auto-learn")
    def auto_learn():
        learner = engine.auto_learn
        return render_template(
            "auto_learn.html",
            active_page="auto_learn",
            page_title="AUTO LEARN",
            auto_learn_status=learner.status() if learner is not None else None,
            auto_learn_topics=learner.list_topics() if learner is not None else [],
            auto_learn_history=learner.history(limit=12) if learner is not None else None,
        )

    @app.route("/deep-reader")
    def deep_reader():
        reader = engine.deep_reader
        return render_template(
            "deep_reader.html",
            active_page="deep_reader",
            page_title="DEEP READER",
            reader_status=reader.status() if reader is not None else None,
        )

    @app.route("/code-intelligence")
    def code_intelligence():
        ci = engine.code_intelligence
        return render_template(
            "code_intelligence.html",
            active_page="code_intelligence",
            page_title="CODE INTELLIGENCE",
            ci_status=ci.status() if ci is not None else None,
            ci_scan=ci.scan_project() if ci is not None else None,
            ci_proposals=[p.to_dict() for p in ci.storage.list_proposals(limit=20)] if ci is not None else [],
            ci_reports=[r.to_dict() for r in ci.storage.list_reports(limit=20)] if ci is not None else [],
        )

    @app.route("/dark-shield")
    def dark_shield():
        return render_template("dark_shield.html", active_page="dark_shield", page_title="DARK SHIELD")

    @app.route("/dark-evolution")
    def dark_evolution():
        de = engine.dark_evolution
        ci = engine.code_intelligence
        de_status = de.status() if de is not None else None
        de_scan = de.latest_scan() if de is not None else {"ok": True, "scan": None, "findings": []}
        de_proposals = de.list_proposals(limit=60)["items"] if de is not None else []
        de_history = de.history(limit=50)["items"] if de is not None else []
        de_reports = de.list_reports(limit=30)["items"] if de is not None else []
        return render_template(
            "dark_evolution.html",
            active_page="dark_evolution",
            page_title="DARK EVOLUTION",
            de_status=de_status,
            de_scan=de_scan,
            de_proposals=de_proposals,
            de_history=de_history,
            de_reports=de_reports,
            ci_report=ci.evolution_report() if ci is not None else None,
        )

    @app.route("/ascension-chat")
    def ascension_chat():
        chat = engine.ascension_chat
        return render_template(
            "ascension_chat.html",
            active_page="ascension_chat",
            page_title="ASCENSION CHAT",
            chat_status=chat.status() if chat is not None else None,
        )

    @app.route("/ghost-agent")
    def ghost_agent_page():
        ghost = engine.ghost_agent
        return render_template(
            "ghost_agent.html",
            active_page="ghost_agent",
            page_title="GHOST AGENT",
            ghost_status=ghost.status() if ghost is not None else None,
        )

    @app.route("/simulation-engine")
    def simulation_engine_page():
        sim = engine.simulation_engine
        return render_template(
            "simulation_engine.html",
            active_page="simulation_engine",
            page_title="SIMULATION ENGINE",
            sim_status=sim.status() if sim is not None else None,
        )

    @app.route("/system-logs")
    def system_logs():
        return render_template(
            "system_logs.html",
            active_page="system_logs",
            page_title="SYSTEM LOGS",
            initial_logs=engine.get_logs(limit=60),
        )

    @app.route("/settings")
    def settings():
        return render_template(
            "settings.html",
            active_page="settings",
            page_title="SETTINGS",
            engine_config=engine.config.to_public_dict(),
        )

    # ------------------------------------------------------------------
    # Phase 02 Real Engine JSON APIs
    # ------------------------------------------------------------------

    @app.route("/api/engine/status", methods=["GET"])
    def api_engine_status():
        return jsonify(engine.get_status())

    @app.route("/api/engine/health-check", methods=["POST"])
    def api_engine_health_check():
        return jsonify(engine.run_health_check(auto_recover=True))

    @app.route("/api/engine/modules", methods=["GET"])
    def api_engine_modules():
        return jsonify({
            "summary": engine.registry.summary_counts(),
            "items": engine.get_modules(),
        })

    @app.route("/api/engine/modules/<name>/start", methods=["POST"])
    def api_module_start(name: str):
        result = engine.start_module(name)
        status_code = 200 if result.get("ok") else (404 if result.get("state") == "missing" else 409)
        return jsonify(result), status_code

    @app.route("/api/engine/modules/<name>/stop", methods=["POST"])
    def api_module_stop(name: str):
        result = engine.stop_module(name)
        status_code = 200 if result.get("ok") else (404 if result.get("state") == "missing" else 409)
        return jsonify(result), status_code

    @app.route("/api/engine/modules/<name>/restart", methods=["POST"])
    def api_module_restart(name: str):
        result = engine.restart_module(name)
        status_code = 200 if result.get("ok") else (404 if result.get("state") == "missing" else 409)
        return jsonify(result), status_code

    # ------------------------------------------------------------------
    # Phase 12 Module enable/disable toggles (Master Control Center)
    # ------------------------------------------------------------------

    @app.route("/api/engine/modules/<name>/enable", methods=["POST"])
    def api_module_enable(name: str):
        """Enable a module by removing it from disabled_modules config."""
        cfg = engine.config
        if name in cfg.disabled_modules:
            cfg.disabled_modules.remove(name)
        try:
            save_config(cfg, cfg.resolved_config_path())
        except Exception as exc:
            return jsonify({"ok": False, "module": name, "error": f"Failed to save config: {exc}"}), 500
        # Re-start the module if engine is running
        if engine.is_running:
            result = engine.start_module(name)
            return jsonify({"ok": True, "module": name, "enabled": True, "started": result.get("ok", False), "state": result.get("state")})
        return jsonify({"ok": True, "module": name, "enabled": True, "started": False})

    @app.route("/api/engine/modules/<name>/disable", methods=["POST"])
    def api_module_disable(name: str):
        """Disable a module by adding it to disabled_modules config."""
        rec = engine.registry.get_module(name)
        if rec is None:
            return jsonify({"ok": False, "module": name, "error": "Module not found."}), 404
        if rec.get("state") == "unavailable":
            return jsonify({"ok": False, "module": name, "error": "Module is unavailable."}), 409
        cfg = engine.config
        if name not in cfg.disabled_modules:
            cfg.disabled_modules.append(name)
        try:
            save_config(cfg, cfg.resolved_config_path())
        except Exception as exc:
            return jsonify({"ok": False, "module": name, "error": f"Failed to save config: {exc}"}), 500
        # Stop the module if it's running
        if engine.is_running and rec.get("state") in ("operational", "degraded"):
            result = engine.stop_module(name)
            return jsonify({"ok": True, "module": name, "enabled": False, "stopped": result.get("ok", False), "state": result.get("state")})
        return jsonify({"ok": True, "module": name, "enabled": False, "stopped": False})

    @app.route("/api/engine/tasks", methods=["GET"])
    def api_engine_tasks():
        return jsonify(engine.get_tasks())

    @app.route("/api/engine/events", methods=["GET"])
    def api_engine_events():
        # Validate query input: cap length and clamp the page size.
        topic = (request.args.get("topic") or "").strip()[:60] or None
        try:
            limit = int(request.args.get("limit", "40"))
        except (TypeError, ValueError):
            limit = 40
        limit = max(1, min(limit, 200))
        return jsonify({
            "stats": engine.event_bus.stats(),
            "items": engine.get_events(topic=topic, limit=limit),
        })

    @app.route("/api/engine/logs", methods=["GET"])
    def api_engine_logs():
        # Validate query input: allowed levels only, capped text length, clamped limit.
        level = (request.args.get("level") or "").strip().upper() or None
        if level not in (None, "ALL", "DEBUG", "INFO", "WARN", "WARNING", "ERROR", "CRITICAL"):
            level = None
        source = (request.args.get("source") or "").strip()[:80] or None
        search = (request.args.get("q") or "").strip()[:120] or None
        try:
            limit = int(request.args.get("limit", "100"))
        except (TypeError, ValueError):
            limit = 100
        limit = max(1, min(limit, 500))
        return jsonify({
            "stats": engine.logger.stats(),
            "items": engine.get_logs(level=level, source=source, search=search, limit=limit),
        })

    @app.route("/api/engine/config", methods=["GET"])
    def api_engine_config():
        return jsonify(engine.config.to_public_dict())

    @app.route("/api/engine/mcc-readouts", methods=["GET"])
    def api_mcc_readouts():
        """Phase 12 MCC readouts: low-RAM CPU/RAM + active model telemetry."""
        health = engine.health_monitor.last_snapshot()
        health_dict = health.to_dict() if health else {}

        mm = engine.multi_model_intelligence
        model_readouts = {}
        if mm is not None:
            mm_status = mm.status()
            model_readouts = {
                "default_text_model": mm_status.get("default_text_model"),
                "default_vision_model": mm_status.get("default_vision_model"),
                "free_only_default": mm_status.get("free_only_default"),
                "allow_paid_models": mm_status.get("allow_paid_models"),
                "providers": mm_status.get("providers", {}),
                "registry_count": mm_status.get("registry", {}).get("count", 0),
            }

        return jsonify({
            "ok": True,
            "health": health_dict,
            "ram": {
                "total_mb": health_dict.get("memory_total_mb"),
                "available_mb": health_dict.get("memory_available_mb"),
                "used_percent": health_dict.get("memory_used_percent"),
                "process_rss_mb": health_dict.get("process_rss_mb"),
                "low_memory_warning": health_dict.get("low_memory_warning"),
            },
            "models": model_readouts,
        })

    # ------------------------------------------------------------------
    # DARK CODEX: BLACK GENESIS — read-only status endpoint
    # ------------------------------------------------------------------

    @app.route("/api/codex/status", methods=["GET"])
    def api_codex_status():
        """Read-only status snapshot derived from real engine state and logs."""
        status = engine.get_status()
        health = status["health"]
        engine_state = status["engine"]["state"]
        modules_by_name = {m["name"]: m for m in status["modules"]["items"]}
        scheduler = status["scheduler"]
        tasks = engine.get_tasks()
        active_task_items = [t for t in tasks.get("active_tasks", []) if isinstance(t, dict)]
        active_tasks = [t.get("name") for t in active_task_items]
        running_tasks = [
            t.get("name") for t in active_task_items
            if str(t.get("state", "")).lower() in ("running", "starting")
        ]
        last_duration_ms = None
        for item in tasks.get("recent_history", []):
            if isinstance(item, dict) and item.get("last_duration_ms") is not None:
                last_duration_ms = item.get("last_duration_ms")
                break

        logs = engine.get_logs(limit=200)
        last_error = None
        last_success = None
        for entry in logs:
            lvl = entry.get("level")
            if last_error is None and lvl in ("ERROR", "CRITICAL"):
                last_error = entry
            if last_success is None and lvl == "INFO" and not entry.get("error_message"):
                last_success = entry
            if last_error is not None and last_success is not None:
                break

        state_map = {
            "operational": "OPERATIONAL",
            "starting": "PROCESSING",
            "stopping": "PROCESSING",
            "degraded": "PROCESSING",
            "inactive": "INACTIVE",
            "registered": "INACTIVE",
            "failed": "ERROR",
        }

        def codex_state(internal_name: str) -> tuple:
            if internal_name == "__core__":
                if engine_state in ("operational", "degraded"):
                    busy = bool(running_tasks)
                    return ("PROCESSING" if busy else "OPERATIONAL"), engine_state, None
                raw = "failed" if engine_state == "failed" else ("stopped" if engine_state == "stopped" else engine_state)
                return ("ERROR" if raw == "failed" else "UNKNOWN"), raw, None
            rec = modules_by_name.get(internal_name)
            if rec is None:
                return "UNKNOWN", "missing", None
            raw = rec.get("state", "unknown")
            return state_map.get(raw, "UNKNOWN"), raw, rec

        definitions = [
            ("black_core", "BLACK CORE", "Neurális mag", "__core__", "neural_core", "Neurális mag (core)"),
            ("shadow_archive", "SHADOW ARCHIVE", "Árnyékmemória", "shadow_memory", "shadow_memory", "Árnyékmemória (storage)"),
            ("codex_engine", "CODEX ENGINE", "Kódintelligencia", "code_intelligence", "code_intelligence", "Kódintelligencia (cognition)"),
            ("obsidian_shield", "OBSIDIAN SHIELD", "Sötét pajzs", "dark_shield", "dark_shield", "Sötét pajzs (security)"),
            ("deep_void", "DEEP VOID", "Mély olvasó", "deep_reader", "deep_reader", "Mély olvasó (analysis)"),
            ("phantom_matrix", "PHANTOM MATRIX", "Szimulációs motor", "simulation_engine", "simulation_engine_page", "Szimulációs motor (simulation)"),
            ("neural_evolution", "NEURAL EVOLUTION", "Automatikus tanulás", "auto_learn", "auto_learn", "Automatikus tanulás (evolution)"),
            ("forbidden_vault", "FORBIDDEN VAULT", "Tudástároló", "knowledge_vault", "knowledge_vault", "Tudástároló (knowledge)"),
            ("black_box", "BLACK BOX", "Rendszernaplók", "structured_logger", "system_logs", "Rendszernaplók (logs)"),
        ]

        codex_modules = []
        for codex_id, label, subtitle, internal, endpoint, description in definitions:
            state, raw, rec = codex_state(internal)
            detail = ""
            if rec is not None:
                detail = rec.get("last_error") or rec.get("disabled_reason") or ""
            if internal == "__core__":
                detail = status["engine"].get("last_error") or ""
            codex_modules.append({
                "id": codex_id,
                "name": label,
                "subtitle": subtitle,
                "description": description,
                "internal_name": internal,
                "state": state,
                "raw_state": raw,
                "phase": rec.get("phase") if rec else "02",
                "category": rec.get("category") if rec else "core",
                "implemented": True if internal == "__core__" else bool(rec and rec.get("implemented")),
                "detail": detail,
                "endpoint": endpoint,
                "last_error": detail or None,
                "error_count": int(rec.get("error_count", 0)) if rec else 0,
                "activity": (
                    "busy" if state == "PROCESSING"
                    else "active" if state == "OPERATIONAL"
                    else "error" if state == "ERROR"
                    else "idle"
                ),
                "has_error": bool(detail) or state == "ERROR",
            })

        def _entry_summary(entry):
            if not entry:
                return None
            return {
                "timestamp": entry.get("timestamp"),
                "level": entry.get("level"),
                "source": entry.get("source"),
                "message": entry.get("message"),
            }

        return jsonify({
            "ok": True,
            "timestamp": health.get("timestamp"),
            "engine": {
                "state": engine_state,
                "running": status["engine"].get("running"),
                "uptime_s": health.get("uptime_s"),
                "started_at": status["engine"].get("started_at"),
                "last_error": status["engine"].get("last_error"),
                "thread_count": health.get("thread_count"),
            },
            "health": {
                "cpu_percent": health.get("cpu_percent"),
                "memory_used_percent": health.get("memory_used_percent"),
                "memory_total_mb": health.get("memory_total_mb"),
                "memory_available_mb": health.get("memory_available_mb"),
                "process_rss_mb": health.get("process_rss_mb"),
                "low_memory_warning": health.get("low_memory_warning"),
                "disk_io_mb_s": health.get("disk_io_mb_s"),
                "disk_used_percent": health.get("disk_used_percent"),
                "net_io_mb_s": health.get("net_io_mb_s"),
            },
            "scheduler": {
                "active_count": scheduler.get("active_count", 0),
                "total_executed": scheduler.get("total_executed", 0),
                "total_failed": scheduler.get("total_failed", 0),
                "active_tasks": active_tasks,
                "last_duration_ms": last_duration_ms,
            },
            "processing": {
                "active": bool(running_tasks),
                "active_tasks": running_tasks,
                "scheduled_tasks": active_tasks,
            },
            "modules": codex_modules,
            "module_counts": status["modules"]["summary"],
            "last_success": _entry_summary(last_success),
            "last_error": _entry_summary(last_error),
        })

    @app.route("/api/system-status", methods=["GET"])
    def api_system_status():
        """Read-only central state snapshot for the frontend state store.

        Derived only from real engine state, health metrics and logs. No random data.
        """
        base = api_codex_status().get_json() or {}
        modules = base.get("modules", [])
        core = next((m for m in modules if m.get("id") == "black_core"), {})
        health = base.get("health", {})
        sched = base.get("scheduler", {})
        engine_info = base.get("engine", {})
        counts = base.get("module_counts", {}) or {}
        active_module_count = int(counts.get("operational", 0)) + int(counts.get("degraded", 0))
        module_errors = [
            {
                "id": m.get("id"),
                "name": m.get("name"),
                "state": m.get("state"),
                "detail": m.get("detail") or "",
            }
            for m in modules
            if m.get("state") == "ERROR" or m.get("last_error")
        ]

        processing = dict(base.get("processing", {}))
        processing.update({
            "active_count": sched.get("active_count", 0),
            "total_executed": sched.get("total_executed", 0),
            "total_failed": sched.get("total_failed", 0),
        })

        base["state"] = "online"
        base["backend"] = {"connected": True, "source": "engine", "api": "/api/system-status"}
        base["ai_core"] = {
            "state": core.get("state", "UNKNOWN"),
            "raw_state": engine_info.get("state"),
            "running": engine_info.get("running"),
            "uptime_s": engine_info.get("uptime_s"),
            "started_at": engine_info.get("started_at"),
            "last_error": engine_info.get("last_error"),
            "thread_count": engine_info.get("thread_count"),
        }
        base["module_states"] = {m.get("id"): m.get("state") for m in modules}
        base["processing"] = processing
        base["errors"] = {
            "last_error": base.get("last_error"),
            "engine_last_error": engine_info.get("last_error"),
            "module_errors": module_errors,
            "total_failed": sched.get("total_failed", 0),
        }
        base["performance"] = {
            "cpu_percent": health.get("cpu_percent"),
            "memory_used_percent": health.get("memory_used_percent"),
            "memory_total_mb": health.get("memory_total_mb"),
            "memory_available_mb": health.get("memory_available_mb"),
            "process_rss_mb": health.get("process_rss_mb"),
            "low_memory_warning": health.get("low_memory_warning"),
            "uptime_s": engine_info.get("uptime_s"),
            "active_module_count": active_module_count,
            "module_counts": counts,
            "processing_time_ms": sched.get("last_duration_ms"),
            "last_success": base.get("last_success"),
        }
        return jsonify(base)

    # ------------------------------------------------------------------
    # Phase 12 Oracle Engine cognitive decision-support APIs
    # ------------------------------------------------------------------
    def _require_oracle():
        oracle = engine.oracle_engine
        if oracle is None:
            return None, (jsonify({"ok": False, "error": "Oracle Engine module is currently inactive."}), 503)
        return oracle, None

    def _oracle_int(name: str, default: int, minimum: int = 1, maximum: int = 500) -> int:
        try:
            value = int(request.args.get(name, default))
        except (TypeError, ValueError):
            value = default
        return max(minimum, min(value, maximum))

    @app.route("/api/oracle/status", methods=["GET"])
    def api_oracle_status():
        oracle, err = _require_oracle()
        if err:
            return err
        return jsonify(oracle.status())

    @app.route("/api/oracle/analyze", methods=["POST"])
    def api_oracle_analyze():
        oracle, err = _require_oracle()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        query = str(body.get("query") or body.get("request") or "")
        max_attempts = body.get("max_attempts")
        try:
            max_attempts = int(max_attempts) if max_attempts not in (None, "") else None
        except (TypeError, ValueError):
            max_attempts = None
        include_context = bool(body.get("include_context", True))
        actor = str(body.get("actor") or "user")
        try:
            result = oracle.analyze(
                query,
                max_attempts=max_attempts,
                include_context=include_context,
                actor=actor,
            )
        except Exception as exc:
            return jsonify({"ok": False, "status": "error", "message_hu": "Belső elemzési hiba."}), 500
        status_code = 200 if result.get("ok") else (409 if result.get("error") == "no_attempts_left" else 400)
        return jsonify(result), status_code

    @app.route("/api/oracle/decisions", methods=["GET"])
    def api_oracle_decisions():
        oracle, err = _require_oracle()
        if err:
            return err
        limit = _oracle_int("limit", 50, 1, 500)
        return jsonify(oracle.decisions(limit))

    @app.route("/api/oracle/decisions/<decision_id>", methods=["GET"])
    def api_oracle_decision(decision_id: str):
        oracle, err = _require_oracle()
        if err:
            return err
        result = oracle.get_decision(decision_id)
        return jsonify(result), (200 if result.get("ok") else 404)

    @app.route("/api/oracle/decisions/<decision_id>/retry", methods=["POST"])
    def api_oracle_decision_retry(decision_id: str):
        oracle, err = _require_oracle()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        include_context = bool(body.get("include_context", True))
        actor = str(body.get("actor") or "user")
        result = oracle.retry_decision(decision_id, include_context=include_context, actor=actor)
        if not result.get("ok"):
            status_code = 404 if result.get("error") == "not_found" else 409
            return jsonify(result), status_code
        return jsonify(result), 200

    # ------------------------------------------------------------------
    # Phase 13 Ghost Agent supervised workflow APIs
    # ------------------------------------------------------------------
    def _require_ghost():
        ghost = engine.ghost_agent
        if ghost is None:
            return None, (jsonify({"ok": False, "error": "Ghost Agent module is currently inactive."}), 503)
        return ghost, None

    def _ghost_json_value(name: str, default=None):
        if request.is_json:
            body = request.get_json(silent=True) or {}
            return body.get(name, default)
        return request.form.get(name, default)

    def _ghost_parse_edits(value) -> List[Dict[str, Any]]:
        if value is None or value == "":
            return []
        if isinstance(value, dict):
            return [value]
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid edits JSON: {exc}") from exc
            return _ghost_parse_edits(parsed)
        raise ValueError("edits must be a JSON array of objects.")

    def _ghost_response(result: Dict[str, Any], not_found: bool = False) -> tuple:
        if result.get("ok"):
            return jsonify(result), 200
        message = str(result.get("error") or "Request failed.")
        lowered = message.lower()
        if not_found or "not found" in lowered:
            code = 404
        elif any(token in lowered for token in ("waiting for approval", "already running", "blocked", "cannot be")):
            code = 409
        else:
            code = 400
        return jsonify(result), code

    @app.route("/api/ghost/status", methods=["GET"])
    def api_ghost_status():
        ghost, err = _require_ghost()
        if err:
            return err
        return jsonify(ghost.status())

    @app.route("/api/ghost/tasks", methods=["POST"])
    @app.route("/api/ghost/workflows", methods=["POST"])
    def api_ghost_create_task():
        ghost, err = _require_ghost()
        if err:
            return err
        try:
            files_value = _ghost_json_value("files", None)
            if files_value is None and not request.is_json:
                files_value = request.form.get("files")
            if isinstance(files_value, str):
                files = [part.strip() for part in files_value.split(",") if part.strip()]
            elif isinstance(files_value, list):
                files = [str(item) for item in files_value]
            else:
                files = []

            edits = _ghost_parse_edits(_ghost_json_value("edits", None))
            document_file = request.files.get("document") if not request.is_json else None
            document_bytes = None
            document_name = None
            if document_file and document_file.filename:
                document_name = document_file.filename
                document_bytes = document_file.read(ghost.config.max_file_bytes + 1)
                if len(document_bytes) > ghost.config.max_file_bytes:
                    return jsonify({"ok": False, "error": "Document exceeds max_file_bytes."}), 400

            document_path = _ghost_json_value("document_path", None) or None
            if document_path is None and not request.is_json:
                document_path = request.form.get("document_path") or None

            result = ghost.create_task(
                request=str(_ghost_json_value("request", "") or ""),
                files=files,
                query=_ghost_json_value("query", None) or None,
                document_path=str(document_path) if document_path else None,
                document_name=document_name,
                document_bytes=document_bytes,
                edits=edits,
                run_tests=bool(_ghost_json_value("run_tests", False)),
                actor=str(_ghost_json_value("actor", "user") or "user"),
                options=_ghost_json_value("options", None) if isinstance(_ghost_json_value("options", None), dict) else None,
                auto_execute=bool(_ghost_json_value("auto_execute", False)),
            )
            return jsonify(result), 201
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            engine.logger.error("ghost_agent", "Create task failed", error=exc)
            return jsonify({"ok": False, "error": f"Internal error: {exc}"}), 500

    @app.route("/api/ghost/workflows", methods=["GET"])
    def api_ghost_list_workflows():
        ghost, err = _require_ghost()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", 50))
        except ValueError:
            limit = 50
        status = request.args.get("status") or None
        return jsonify({"ok": True, "items": ghost.list_workflows(limit=limit, status=status)})

    @app.route("/api/ghost/workflows/<workflow_id>", methods=["GET"])
    def api_ghost_get_workflow(workflow_id: str):
        ghost, err = _require_ghost()
        if err:
            return err
        workflow = ghost.get_workflow(workflow_id)
        if workflow is None:
            return jsonify({"ok": False, "error": "Workflow not found.", "workflow_id": workflow_id}), 404
        return jsonify(workflow)

    @app.route("/api/ghost/workflows/<workflow_id>/execute", methods=["POST"])
    def api_ghost_execute(workflow_id: str):
        ghost, err = _require_ghost()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = ghost.start_execution(
            workflow_id,
            actor=str(body.get("actor") or "user"),
            resume=bool(body.get("resume", False)),
        )
        return _ghost_response(result)

    @app.route("/api/ghost/workflows/<workflow_id>/resume", methods=["POST"])
    def api_ghost_resume(workflow_id: str):
        ghost, err = _require_ghost()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = ghost.resume_workflow(workflow_id, actor=str(body.get("actor") or "user"))
        return _ghost_response(result)

    @app.route("/api/ghost/workflows/<workflow_id>/stop", methods=["POST"])
    def api_ghost_stop(workflow_id: str):
        ghost, err = _require_ghost()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = ghost.stop_workflow(workflow_id, actor=str(body.get("actor") or "user"))
        return _ghost_response(result)

    @app.route("/api/ghost/workflows/<workflow_id>/revoke", methods=["POST"])
    def api_ghost_revoke(workflow_id: str):
        ghost, err = _require_ghost()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = ghost.revoke_workflow(
            workflow_id,
            actor=str(body.get("actor") or "user"),
            reason=str(body.get("reason") or "Revoked by user."),
            rollback_applied=bool(body.get("rollback_applied", False)),
        )
        return _ghost_response(result)

    @app.route("/api/ghost/workflows/<workflow_id>/rollback", methods=["POST"])
    def api_ghost_rollback(workflow_id: str):
        ghost, err = _require_ghost()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = ghost.rollback_workflow(
            workflow_id,
            actor=str(body.get("actor") or "user"),
            reason=str(body.get("reason") or "Rollback requested by user."),
        )
        return _ghost_response(result)

    @app.route("/api/ghost/approvals", methods=["GET"])
    def api_ghost_list_approvals():
        ghost, err = _require_ghost()
        if err:
            return err
        status = request.args.get("status") or None
        try:
            limit = int(request.args.get("limit", 100))
        except ValueError:
            limit = 100
        return jsonify({"ok": True, "items": ghost.list_approvals(status=status, limit=limit)})

    @app.route("/api/ghost/approvals/<approval_id>/approve", methods=["POST"])
    def api_ghost_approve(approval_id: str):
        ghost, err = _require_ghost()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = ghost.approve_approval(
            approval_id,
            actor=str(body.get("actor") or "user"),
            comment=str(body.get("comment") or ""),
        )
        return _ghost_response(result)

    @app.route("/api/ghost/approvals/<approval_id>/reject", methods=["POST"])
    def api_ghost_reject(approval_id: str):
        ghost, err = _require_ghost()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = ghost.reject_approval(
            approval_id,
            actor=str(body.get("actor") or "user"),
            reason=str(body.get("reason") or "Rejected by user."),
        )
        return _ghost_response(result)

    @app.route("/api/ghost/approvals/<approval_id>/revoke", methods=["POST"])
    def api_ghost_revoke_approval(approval_id: str):
        ghost, err = _require_ghost()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = ghost.revoke_approval(
            approval_id,
            actor=str(body.get("actor") or "user"),
            reason=str(body.get("reason") or "Revoked by user."),
        )
        return _ghost_response(result)

    # ------------------------------------------------------------------
    # Phase 14 Real Simulation Engine APIs
    # ------------------------------------------------------------------

    def _require_simulation():
        sim = engine.simulation_engine
        if sim is None:
            return None, (jsonify({"ok": False, "error": "Simulation Engine module is currently inactive."}), 503)
        return sim, None

    @app.route("/api/simulation/status", methods=["GET"])
    def api_simulation_status():
        sim, err = _require_simulation()
        if err:
            return err
        return jsonify(sim.status())

    @app.route("/api/simulation/scenarios", methods=["GET", "POST"])
    def api_simulation_scenarios():
        sim, err = _require_simulation()
        if err:
            return err
        if request.method == "GET":
            status = request.args.get("status") or None
            try:
                limit = int(request.args.get("limit", "100"))
            except ValueError:
                limit = 100
            items = sim.list_scenarios(status=status)
            return jsonify({"ok": True, "items": items[:limit], "count": len(items)})
        body = request.get_json(silent=True) or {}
        try:
            result = sim.create_scenario(
                name=str(body.get("name", "")),
                description=str(body.get("description", "")),
                conditions=body.get("conditions") if isinstance(body.get("conditions"), dict) else {},
                variables=body.get("variables") if isinstance(body.get("variables"), dict) else {},
                actor=str(body.get("actor") or "operator"),
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), (201 if result.get("ok") else 400)

    @app.route("/api/simulation/scenarios/<sid>", methods=["GET", "PATCH", "DELETE"])
    def api_simulation_scenario_detail(sid: str):
        sim, err = _require_simulation()
        if err:
            return err
        if request.method == "GET":
            result = sim.get_scenario(sid)
            if result is None:
                return jsonify({"ok": False, "error": "Scenario not found."}), 404
            return jsonify({"ok": True, "scenario": result})
        if request.method == "DELETE":
            actor = (request.get_json(silent=True) or {}).get("actor", "operator")
            result = sim.delete_scenario(sid, actor=str(actor))
            return jsonify(result), (200 if result.get("ok") else 404)
        body = request.get_json(silent=True) or {}
        try:
            result = sim.update_scenario(
                sid,
                name=body.get("name"),
                description=body.get("description"),
                conditions=body.get("conditions") if isinstance(body.get("conditions"), dict) else None,
                variables=body.get("variables") if isinstance(body.get("variables"), dict) else None,
                actor=str(body.get("actor") or "operator"),
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), (200 if result.get("ok") else 400)

    @app.route("/api/simulation/scenarios/<sid>/outcomes", methods=["GET", "POST"])
    def api_simulation_outcomes(sid: str):
        sim, err = _require_simulation()
        if err:
            return err
        if request.method == "GET":
            predicted = request.args.get("predicted")
            measured = request.args.get("measured")
            pred = None if predicted is None else predicted.lower() in ("1", "true", "yes")
            meas = None if measured is None else measured.lower() in ("1", "true", "yes")
            items = sim.list_outcomes(sid, predicted=pred, measured=meas)
            return jsonify({"ok": True, "scenario_id": sid, "items": items, "count": len(items)})
        body = request.get_json(silent=True) or {}
        try:
            result = sim.add_outcome(
                scenario_id=sid,
                label=str(body.get("label", "")),
                probability=float(body.get("probability", 0.5)),
                impact=float(body.get("impact", 0.5)),
                risk=float(body.get("risk", 0.5)),
                predicted=bool(body.get("predicted", True)),
                actor=str(body.get("actor") or "operator"),
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), (201 if result.get("ok") else 400)

    @app.route("/api/simulation/outcomes/<oid>/measure", methods=["POST"])
    def api_simulation_outcome_measure(oid: str):
        sim, err = _require_simulation()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            value = float(body.get("value"))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "A numeric 'value' is required."}), 400
        result = sim.record_measurement(oid, value, actor=str(body.get("actor") or "operator"))
        return jsonify(result), (200 if result.get("ok") else 404)

    @app.route("/api/simulation/outcomes/<oid>", methods=["DELETE"])
    def api_simulation_outcome_delete(oid: str):
        sim, err = _require_simulation()
        if err:
            return err
        actor = (request.get_json(silent=True) or {}).get("actor", "operator")
        result = sim.delete_outcome(oid, actor=str(actor))
        return jsonify(result), (200 if result.get("ok") else 404)

    @app.route("/api/simulation/scenarios/<sid>/compare", methods=["GET"])
    def api_simulation_compare(sid: str):
        sim, err = _require_simulation()
        if err:
            return err
        return jsonify(sim.compare_outcomes(sid))

    @app.route("/api/simulation/scenarios/<sid>/risk", methods=["GET"])
    def api_simulation_risk(sid: str):
        sim, err = _require_simulation()
        if err:
            return err
        return jsonify(sim.analyze_risk(sid))

    @app.route("/api/simulation/runs", methods=["GET", "POST"])
    def api_simulation_runs():
        sim, err = _require_simulation()
        if err:
            return err
        if request.method == "GET":
            scenario_id = request.args.get("scenario_id") or None
            status = request.args.get("status") or None
            items = sim.history(scenario_id=scenario_id, status=status)
            return jsonify({"ok": True, "items": items, "count": len(items)})
        body = request.get_json(silent=True) or {}
        result = sim.start_run(
            scenario_id=str(body.get("scenario_id", "")),
            actor=str(body.get("actor") or "operator"),
        )
        return jsonify(result), (201 if result.get("ok") else 400)

    @app.route("/api/simulation/runs/<rid>", methods=["GET", "POST"])
    def api_simulation_run_detail(rid: str):
        sim, err = _require_simulation()
        if err:
            return err
        if request.method == "GET":
            result = sim.get_run(rid)
            if result is None:
                return jsonify({"ok": False, "error": "Run not found."}), 404
            return jsonify({"ok": True, "run": result})
        body = request.get_json(silent=True) or {}
        action = str(body.get("action", "")).strip().lower()
        actor = str(body.get("actor") or "operator")
        if action == "pause":
            result = sim.pause_run(rid, actor=actor)
        elif action == "stop":
            result = sim.stop_run(rid, actor=actor)
        elif action == "complete":
            result = sim.complete_run(rid, actor=actor)
        else:
            return jsonify({"ok": False, "error": "action must be one of: pause, stop, complete."}), 400
        return jsonify(result), (200 if result.get("ok") else 400)

    @app.route("/api/simulation/reports", methods=["GET", "POST"])
    def api_simulation_reports():
        sim, err = _require_simulation()
        if err:
            return err
        if request.method == "GET":
            scenario_id = request.args.get("scenario_id") or None
            report_type = request.args.get("report_type") or None
            try:
                limit = int(request.args.get("limit", "50"))
            except ValueError:
                limit = 50
            items = sim.list_reports(scenario_id=scenario_id, report_type=report_type, limit=limit)
            return jsonify({"ok": True, "items": items, "count": len(items)})
        body = request.get_json(silent=True) or {}
        result = sim.generate_report(
            scenario_id=str(body.get("scenario_id", "")),
            title=str(body.get("title", "")),
            report_type=str(body.get("report_type", "scenario")),
            actor=str(body.get("actor") or "operator"),
        )
        return jsonify(result), (201 if result.get("ok") else 400)

    @app.route("/api/simulation/reports/<rid>", methods=["GET", "DELETE"])
    def api_simulation_report_detail(rid: str):
        sim, err = _require_simulation()
        if err:
            return err
        if request.method == "GET":
            result = sim.get_report(rid)
            if result is None:
                return jsonify({"ok": False, "error": "Report not found."}), 404
            return jsonify({"ok": True, "report": result})
        actor = (request.get_json(silent=True) or {}).get("actor", "operator")
        result = sim.delete_report(rid, actor=str(actor))
        return jsonify(result), (200 if result.get("ok") else 404)

    @app.route("/api/simulation/scenarios/<sid>/oracle", methods=["POST"])
    def api_simulation_oracle(sid: str):
        sim, err = _require_simulation()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = sim.oracle_consult(
            sid,
            question=str(body.get("question", "")),
            actor=str(body.get("actor") or "operator"),
        )
        return jsonify(result), (200 if result.get("ok") else 400)

    # ------------------------------------------------------------------
    # Phase 03 Real Web Hunter JSON APIs
    # ------------------------------------------------------------------

    def _require_hunter():
        hunter = engine.web_hunter
        if hunter is None:
            return None, (jsonify({"ok": False, "error": "Web Hunter module is currently inactive."}), 503)
        return hunter, None

    @app.route("/api/hunter/status", methods=["GET"])
    def api_hunter_status():
        hunter, err = _require_hunter()
        if err:
            return err
        return jsonify(hunter.status())

    @app.route("/api/hunter/queries", methods=["GET"])
    def api_hunter_queries_list():
        hunter, err = _require_hunter()
        if err:
            return err
        return jsonify({"items": hunter.list_queries()})

    @app.route("/api/hunter/queries", methods=["POST"])
    def api_hunter_queries_add():
        hunter, err = _require_hunter()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        query_text = str(body.get("query", "")).strip()
        if not query_text:
            return jsonify({"ok": False, "error": "Query text is required."}), 400
        try:
            q = hunter.add_query(
                query_text=query_text,
                provider=str(body.get("provider", "")).strip(),
                max_results=int(body.get("max_results", hunter.config.max_results_per_query)),
            )
            return jsonify({"ok": True, "query": q.to_dict()}), 201
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/hunter/queries/<int:query_id>", methods=["DELETE"])
    def api_hunter_queries_delete(query_id: int):
        hunter, err = _require_hunter()
        if err:
            return err
        deleted = hunter.delete_query(query_id)
        return jsonify({"ok": deleted}), (200 if deleted else 404)

    @app.route("/api/hunter/search", methods=["POST"])
    def api_hunter_search():
        hunter, err = _require_hunter()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        query_text = str(body.get("query", "")).strip()
        if not query_text:
            return jsonify({"ok": False, "error": "Query text is required."}), 400
        provider = str(body.get("provider", "")).strip() or None
        try:
            max_results = int(body.get("max_results", hunter.config.max_results_per_query))
            verify = body.get("verify")
            result = hunter.run_search(
                query_text=query_text,
                provider_name=provider,
                max_results=max_results,
                verify=bool(verify) if verify is not None else None,
            )
            return jsonify({"ok": True, **result})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            engine.logger.error("web_hunter", "Search API error", error=exc)
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/hunter/sources", methods=["GET"])
    def api_hunter_sources_list():
        hunter, err = _require_hunter()
        if err:
            return err
        status = request.args.get("status") or None
        domain = request.args.get("domain") or None
        search = request.args.get("q") or None
        try:
            limit = int(request.args.get("limit", "100"))
        except ValueError:
            limit = 100
        items = [s.to_dict() for s in hunter.storage.list_sources(status=status, domain=domain, search=search, limit=limit)]
        return jsonify({"items": items, "stats": hunter.storage.stats()})

    @app.route("/api/hunter/sources/<int:source_id>", methods=["DELETE"])
    def api_hunter_sources_delete(source_id: int):
        hunter, err = _require_hunter()
        if err:
            return err
        deleted = hunter.storage.delete_source(source_id)
        return jsonify({"ok": deleted}), (200 if deleted else 404)

    @app.route("/api/hunter/history", methods=["GET"])
    def api_hunter_history():
        hunter, err = _require_hunter()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", "40"))
        except ValueError:
            limit = 40
        return jsonify({"items": [h.to_dict() for h in hunter.storage.list_history(limit=limit)]})

    @app.route("/api/hunter/config", methods=["GET", "POST"])
    def api_hunter_config():
        hunter, err = _require_hunter()
        if err:
            return err
        if request.method == "GET":
            return jsonify(hunter.config.to_public_dict())
        body = request.get_json(silent=True) or {}
        try:
            allowed = body.get("allowed_domains")
            blocked = body.get("blocked_domains")
            if isinstance(allowed, str):
                allowed = [x.strip() for x in allowed.split(",") if x.strip()]
            if isinstance(blocked, str):
                blocked = [x.strip() for x in blocked.split(",") if x.strip()]
            updated = hunter.update_config(
                active_provider=body.get("active_provider"),
                allowed_domains=allowed,
                blocked_domains=blocked,
                respect_robots_txt=body.get("respect_robots_txt"),
                min_domain_interval_s=body.get("min_domain_interval_s"),
                persist=True,
            )
            return jsonify({"ok": True, "config": updated})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    # ------------------------------------------------------------------
    # Phase 04 Real Deep Reader & Knowledge Vault Integration APIs
    # ------------------------------------------------------------------

    def _require_reader():
        reader = engine.deep_reader
        if reader is None:
            return None, (jsonify({"ok": False, "error": "Deep Reader module is currently inactive."}), 503)
        return reader, None

    @app.route("/api/reader/status", methods=["GET"])
    def api_reader_status():
        reader, err = _require_reader()
        if err:
            return err
        return jsonify(reader.status())

    @app.route("/api/reader/analyze", methods=["POST"])
    def api_reader_analyze():
        reader, err = _require_reader()
        if err:
            return err
        # Supports multipart file upload OR JSON text/content payload
        if request.files and "file" in request.files:
            f = request.files["file"]
            filename = f.filename or "upload.txt"
            raw = f.read(reader.config.max_file_bytes + 1)
            source_url = (request.form.get("source_url") or "").strip() or None
            result = reader.analyze_bytes(filename=filename, data=raw, source_url=source_url)
            code = 200 if result.get("ok") else (400 if result.get("status") == "rejected" else 500)
            return jsonify(result), code

        body = request.get_json(silent=True) or {}
        content = body.get("content", "")
        filename = str(body.get("filename", "notes.txt")).strip() or "notes.txt"
        fmt = str(body.get("format", "")).strip() or None
        source_url = str(body.get("source_url", "")).strip() or None
        if not isinstance(content, str) or not content.strip():
            return jsonify({"ok": False, "error": "Provide an uploaded file or non-empty content text."}), 400
        result = reader.analyze_bytes(
            filename=filename,
            data=content.encode("utf-8"),
            source_url=source_url,
            explicit_format=fmt,
        )
        code = 200 if result.get("ok") else (400 if result.get("status") == "rejected" else 500)
        return jsonify(result), code

    @app.route("/api/reader/history", methods=["GET"])
    def api_reader_history():
        reader, err = _require_reader()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", "40"))
        except ValueError:
            limit = 40
        return jsonify({"items": [h.to_dict() for h in reader.vault.list_history(limit=limit)]})

    @app.route("/api/vault/documents", methods=["GET"])
    def api_vault_documents():
        reader, err = _require_reader()
        if err:
            return err
        cls = request.args.get("classification") or None
        fmt = request.args.get("format") or None
        q = request.args.get("q") or None
        try:
            limit = int(request.args.get("limit", "80"))
        except ValueError:
            limit = 80
        docs = reader.vault.list_documents(classification=cls, file_format=fmt, search=q, limit=limit)
        return jsonify({"items": [d.to_dict() for d in docs], "stats": reader.vault.stats()})

    @app.route("/api/vault/documents/<int:doc_id>", methods=["GET", "DELETE"])
    def api_vault_document_detail(doc_id: int):
        reader, err = _require_reader()
        if err:
            return err
        if request.method == "DELETE":
            deleted = reader.vault.delete_document(doc_id)
            return jsonify({"ok": deleted}), (200 if deleted else 404)
        doc = reader.vault.get_document(doc_id)
        if doc is None:
            return jsonify({"ok": False, "error": "Document not found."}), 404
        return jsonify({"ok": True, "document": doc.to_dict()})

    # ------------------------------------------------------------------
    # Phase 05 Real Persistent Knowledge Vault APIs (SQLite / FTS5)
    # ------------------------------------------------------------------

    def _require_vault():
        vault = engine.knowledge_vault
        if vault is None:
            return None, (jsonify({"ok": False, "error": "Knowledge Vault module is currently inactive."}), 503)
        return vault, None

    @app.route("/api/vault/status", methods=["GET"])
    def api_vault_status():
        vault, err = _require_vault()
        if err:
            return err
        return jsonify(vault.status())

    @app.route("/api/vault/knowledge", methods=["GET"])
    def api_vault_knowledge_list():
        vault, err = _require_vault()
        if err:
            return err
        q = request.args.get("q") or None
        try:
            limit = int(request.args.get("limit", "80"))
            offset = int(request.args.get("offset", "0"))
            min_conf = request.args.get("min_confidence")
            min_confidence = float(min_conf) if min_conf not in (None, "") else None
        except ValueError:
            return jsonify({"ok": False, "error": "Invalid numeric query parameter."}), 400
        filters = {
            "category": request.args.get("category") or None,
            "tag": request.args.get("tag") or None,
            "verification_status": request.args.get("status") or None,
            "min_confidence": min_confidence,
            "only_confirmed": request.args.get("only_confirmed", "").lower() in ("1", "true", "yes"),
            "limit": limit,
            "offset": offset,
        }
        result = vault.search_knowledge(q, **filters) if q else vault.list_knowledge(**filters)
        result["categories"] = vault.store.categories()
        result["tags"] = vault.store.tags()
        return jsonify(result)

    @app.route("/api/vault/knowledge", methods=["POST"])
    def api_vault_knowledge_create():
        vault, err = _require_vault()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        provenance = body.get("provenance")
        if provenance is None:
            provenance = {
                k: body.get(k)
                for k in ("origin_ref", "origin_type", "author", "method", "source_url")
            }
        try:
            result = vault.create_knowledge(
                title=body.get("title", ""),
                content=body.get("content", ""),
                provenance=provenance,
                category=body.get("category", "general"),
                tags=body.get("tags", []),
                summary=body.get("summary", ""),
                confidence=float(body.get("confidence", 0.5)),
                verification_status=body.get("verification_status", "unverified"),
                verified_by=body.get("verified_by"),
                verification_note=body.get("verification_note"),
                created_by=body.get("created_by", "operator"),
                sources=body.get("sources") or [],
                relationships=body.get("relationships") or [],
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), (200 if result.get("duplicate") else 201)

    @app.route("/api/vault/knowledge/<int:item_id>", methods=["GET", "PATCH", "DELETE"])
    def api_vault_knowledge_detail(item_id: int):
        vault, err = _require_vault()
        if err:
            return err
        if request.method == "DELETE":
            result = vault.delete_knowledge(item_id, actor=request.args.get("actor", "operator"))
            return jsonify(result), (200 if result["ok"] else 404)
        if request.method == "GET":
            item = vault.get_knowledge(item_id, include_history=True)
            if item is None:
                return jsonify({"ok": False, "error": "Knowledge item not found."}), 404
            return jsonify({"ok": True, "item": item})
        body = request.get_json(silent=True) or {}
        allowed = {
            "title", "content", "summary", "category", "tags", "confidence",
            "verification_status", "verified_at", "verified_by", "verification_note",
            "provenance", "created_by", "sources",
        }
        changes = {k: v for k, v in body.items() if k in allowed}
        if not changes:
            return jsonify({"ok": False, "error": "No updatable fields provided."}), 400
        result = vault.update_knowledge(item_id, actor=body.get("actor", "operator"), **changes)
        return jsonify(result), (200 if result["ok"] else (409 if result.get("conflict") else 404))

    @app.route("/api/vault/knowledge/<int:item_id>/verify", methods=["POST"])
    def api_vault_knowledge_verify(item_id: int):
        vault, err = _require_vault()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            result = vault.verify_knowledge(
                item_id=item_id,
                status=body.get("status", "unverified"),
                confidence=body.get("confidence"),
                verified_by=body.get("verified_by", "operator"),
                note=body.get("note", ""),
            )
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), (200 if result["ok"] else 404)

    @app.route("/api/vault/knowledge/<int:item_id>/sources", methods=["POST"])
    def api_vault_knowledge_add_source(item_id: int):
        vault, err = _require_vault()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = vault.add_source(item_id, body)
        return jsonify(result), (201 if result["ok"] else 404)

    @app.route("/api/vault/knowledge/<int:item_id>/sources/<int:source_id>", methods=["DELETE"])
    def api_vault_knowledge_delete_source(item_id: int, source_id: int):
        vault, err = _require_vault()
        if err:
            return err
        result = vault.remove_source(item_id, source_id)
        return jsonify(result), (200 if result["ok"] else 404)

    @app.route("/api/vault/knowledge/<int:item_id>/relationships", methods=["GET", "POST"])
    def api_vault_knowledge_relationships(item_id: int):
        vault, err = _require_vault()
        if err:
            return err
        if request.method == "GET":
            if vault.store.get_item(item_id) is None:
                return jsonify({"ok": False, "error": "Knowledge item not found."}), 404
            return jsonify(vault.get_relationships(item_id))
        body = request.get_json(silent=True) or {}
        try:
            result = vault.add_relationship(
                source_id=item_id,
                target_id=int(body.get("target_id", 0)),
                relation_type=str(body.get("relation_type", "relates_to")),
                note=str(body.get("note", "")),
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), (201 if result["ok"] else 400)

    @app.route("/api/vault/knowledge/<int:item_id>/relationships/<int:relationship_id>", methods=["DELETE"])
    def api_vault_knowledge_delete_relationship(item_id: int, relationship_id: int):
        vault, err = _require_vault()
        if err:
            return err
        result = vault.remove_relationship(item_id, relationship_id)
        return jsonify(result), (200 if result["ok"] else 404)

    @app.route("/api/vault/history", methods=["GET"])
    @app.route("/api/vault/knowledge/<int:item_id>/history", methods=["GET"])
    def api_vault_history(item_id: Optional[int] = None):
        vault, err = _require_vault()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", "50"))
        except ValueError:
            limit = 50
        return jsonify(vault.get_history(item_id=item_id, limit=limit))

    @app.route("/api/vault/duplicates", methods=["GET", "POST"])
    def api_vault_duplicates():
        vault, err = _require_vault()
        if err:
            return err
        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            return jsonify(vault.detect_duplicates(
                title=body.get("title"), content=body.get("content"),
                item_id=body.get("item_id"), min_similarity=body.get("min_similarity"),
            ))
        try:
            item_id = int(request.args["item_id"])
        except (KeyError, ValueError):
            matches = []
            seen: set[tuple[int, int]] = set()
            items = vault.store.list_items(limit=100)
            for item in items:
                for m in vault.detect_duplicates(item_id=item.item_id)["matches"]:
                    pair = tuple(sorted((item.item_id, m["item_id"])))
                    if pair not in seen:
                        seen.add(pair)
                        matches.append(m)
            matches.sort(key=lambda m: m["similarity"], reverse=True)
            return jsonify({"ok": True, "threshold": vault.store.duplicate_similarity_threshold, "matches": matches[:40]})
        return jsonify(vault.detect_duplicates(item_id=item_id))

    @app.route("/api/vault/facts", methods=["GET"])
    def api_vault_confirmed_facts():
        """Safe inter-module endpoint: only explicitly verified, high-confidence facts."""
        vault, err = _require_vault()
        if err:
            return err
        return jsonify(vault.get_confirmed_facts(
            category=request.args.get("category") or None,
            limit=int(request.args.get("limit", "100")),
        ))

    @app.route("/api/vault/export", methods=["GET"])
    def api_vault_export():
        vault, err = _require_vault()
        if err:
            return err
        fmt = (request.args.get("format") or "json").lower()
        try:
            result = vault.export(fmt)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        if request.args.get("download") == "1":
            if fmt == "json":
                return Response(
                    json.dumps(result["data"], indent=2, ensure_ascii=False),
                    mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=knowledge_vault_export.json"},
                )
            if fmt == "markdown":
                return Response(
                    result["markdown"],
                    mimetype="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=knowledge_vault_export.md"},
                )
            return send_file(result["path"], as_attachment=True)
        return jsonify(result)

    @app.route("/api/vault/backup", methods=["POST"])
    def api_vault_backup():
        vault, err = _require_vault()
        if err:
            return err
        path = vault.backup()
        return jsonify({"ok": True, "path": str(path), "stats": vault.store.stats()}), 201

    @app.route("/api/vault/import/reader/<int:doc_id>", methods=["POST"])
    def api_vault_import_reader(doc_id: int):
        vault, err = _require_vault()
        if err:
            return err
        reader, reader_err = _require_reader()
        if reader_err:
            return reader_err
        doc = reader.vault.get_document(doc_id)
        if doc is None:
            return jsonify({"ok": False, "error": "Reader document not found."}), 404
        return jsonify(vault.ingest_reader_document(doc.to_dict())), 201

    # ------------------------------------------------------------------
    # Phase 06 Real Persistent Shadow Memory APIs (SQLite / FTS5 / Privacy)
    # ------------------------------------------------------------------

    def _require_memory():
        memory = engine.shadow_memory
        if memory is None:
            return None, (jsonify({"ok": False, "error": "Shadow Memory module is currently inactive."}), 503)
        return memory, None

    def _memory_approval(body: dict):
        appr = body.get("approval")
        if not isinstance(appr, dict):
            appr = {k: body.get(k) for k in ("approved_by", "approved", "note")}
        if "approved" not in appr:
            appr["approved"] = True
        return appr

    def _privacy_error_response(exc):
        return jsonify({
            "ok": False,
            "error": str(exc),
            "privacy_screening": exc.result.to_dict(),
        }), 422

    @app.route("/api/memory/status", methods=["GET"])
    def api_memory_status():
        memory, err = _require_memory()
        if err:
            return err
        return jsonify(memory.status())

    @app.route("/api/memory", methods=["GET"])
    def api_memory_list():
        memory, err = _require_memory()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", "80"))
            offset = int(request.args.get("offset", "0"))
            min_imp = request.args.get("min_importance")
            min_importance = float(min_imp) if min_imp not in (None, "") else None
        except ValueError:
            return jsonify({"ok": False, "error": "Invalid numeric query parameter."}), 400
        filters = {
            "scope": request.args.get("scope") or None,
            "category": request.args.get("category") or None,
            "project": request.args.get("project") or None,
            "session_id": request.args.get("session_id") or None,
            "tag": request.args.get("tag") or None,
            "min_importance": min_importance,
            "only_retrievable": request.args.get("only_retrievable", "").lower() in ("1", "true", "yes"),
            "include_expired": request.args.get("include_expired", "1").lower() not in ("0", "false", "no"),
            "limit": limit,
            "offset": offset,
        }
        q = request.args.get("q") or None
        result = memory.search_memories(q, **filters) if q else memory.list_memories(**filters)
        result["categories"] = memory.store.categories()
        result["projects"] = memory.store.projects()
        result["tags"] = memory.store.tags()
        result["stats"] = memory.store.stats()
        return jsonify(result)

    @app.route("/api/memory", methods=["POST"])
    def api_memory_create():
        memory, err = _require_memory()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            result = memory.create_memory(
                title=body.get("title", ""),
                content=body.get("content", ""),
                approval=_memory_approval(body),
                scope=body.get("scope", "user"),
                project=body.get("project"),
                session_id=body.get("session_id"),
                category=body.get("category", "note"),
                tags=body.get("tags", []),
                importance=float(body.get("importance", 0.5)),
                pinned=bool(body.get("pinned", False)),
                retention_policy=body.get("retention_policy", "ttl"),
                ttl_days=body.get("ttl_days"),
                expires_at=body.get("expires_at"),
                source=body.get("source", "user"),
                conversation_turn_count=body.get("conversation_turn_count"),
                allow_sensitive_pii=bool(body.get("allow_sensitive_pii", False)),
                pii_acknowledgment_note=body.get("pii_acknowledgment_note", ""),
            )
        except (ValueError, TypeError) as exc:
            if hasattr(exc, "result"):
                return _privacy_error_response(exc)
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), (200 if result.get("duplicate") else 201)

    @app.route("/api/memory/summarize", methods=["POST"])
    def api_memory_summarize():
        memory, err = _require_memory()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            result = memory.summarize_conversation(
                summary=body.get("summary", ""),
                session_id=body.get("session_id", ""),
                approval=_memory_approval(body),
                title=body.get("title"),
                project=body.get("project"),
                turn_count=body.get("turn_count"),
                importance=float(body.get("importance", 0.55)),
                tags=body.get("tags"),
                retention_policy=body.get("retention_policy", "ttl"),
                ttl_days=body.get("ttl_days"),
                allow_sensitive_pii=bool(body.get("allow_sensitive_pii", False)),
                pii_acknowledgment_note=body.get("pii_acknowledgment_note", ""),
            )
        except (ValueError, TypeError) as exc:
            if hasattr(exc, "result"):
                return _privacy_error_response(exc)
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), 201

    @app.route("/api/memory/retrieve", methods=["POST", "GET"])
    def api_memory_retrieve():
        """DARCKCHAT GPT context retrieval endpoint."""
        memory, err = _require_memory()
        if err:
            return err
        body = request.get_json(silent=True) if request.method == "POST" else {}
        body = body or {}
        params = request.args if request.method == "GET" else {}
        def pick(key, default=None):
            return body.get(key, params.get(key, default))
        try:
            result = memory.retrieve_for_darckchat_gpt(
                query=str(pick("query", "") or ""),
                scope=pick("scope"),
                project=pick("project"),
                session_id=pick("session_id"),
                category=pick("category"),
                tag=pick("tag"),
                min_importance=float(pick("min_importance")) if pick("min_importance") not in (None, "") else None,
                include_expired=str(pick("include_expired", "0")).lower() in ("1", "true", "yes"),
                include_related=str(pick("include_related", "1")).lower() in ("1", "true", "yes"),
                limit=int(pick("limit")) if pick("limit") not in (None, "") else None,
                record_access=str(pick("record_access", "1")).lower() in ("1", "true", "yes"),
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result)

    @app.route("/api/memory/<int:memory_id>", methods=["GET", "PATCH", "DELETE"])
    def api_memory_detail(memory_id: int):
        memory, err = _require_memory()
        if err:
            return err
        if request.method == "DELETE":
            result = memory.delete_memory(memory_id, actor=request.args.get("actor", "user"))
            return jsonify(result), (200 if result["ok"] else 404)
        if request.method == "GET":
            item = memory.get_memory(memory_id, include_history=True)
            if item is None:
                return jsonify({"ok": False, "error": "Memory not found."}), 404
            return jsonify({"ok": True, "memory": item})
        body = request.get_json(silent=True) or {}
        allowed = {
            "title", "content", "category", "tags", "importance", "pinned",
            "retention_policy", "ttl_days", "expires_at", "scope", "project",
            "session_id", "source", "conversation_turn_count",
        }
        changes = {k: v for k, v in body.items() if k in allowed}
        if not changes:
            return jsonify({"ok": False, "error": "No updatable fields provided."}), 400
        try:
            result = memory.update_memory(
                memory_id,
                actor=body.get("actor", "user"),
                allow_sensitive_pii=bool(body.get("allow_sensitive_pii", False)),
                pii_acknowledgment_note=body.get("pii_acknowledgment_note", ""),
                **changes,
            )
        except (ValueError, TypeError) as exc:
            if hasattr(exc, "result"):
                return _privacy_error_response(exc)
            return jsonify({"ok": False, "error": str(exc)}), 400
        status = 200 if result["ok"] else (
            422 if result.get("privacy_screening") else (409 if result.get("conflict") else 404)
        )
        return jsonify(result), status

    @app.route("/api/memory/<int:memory_id>/pin", methods=["POST"])
    def api_memory_pin(memory_id: int):
        memory, err = _require_memory()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        result = memory.pin_memory(memory_id, pinned=bool(body.get("pinned", True)), actor=body.get("actor", "user"))
        return jsonify(result), (200 if result["ok"] else 404)

    @app.route("/api/memory/<int:memory_id>/expiration", methods=["POST"])
    def api_memory_expiration(memory_id: int):
        memory, err = _require_memory()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            result = memory.set_expiration(
                memory_id,
                retention_policy=body.get("retention_policy"),
                ttl_days=body.get("ttl_days"),
                expires_at=body.get("expires_at"),
                actor=body.get("actor", "user"),
                clear_expiration=bool(body.get("clear_expiration", False)),
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), (200 if result["ok"] else 404)

    @app.route("/api/memory/<int:memory_id>/approve", methods=["POST"])
    def api_memory_approve(memory_id: int):
        memory, err = _require_memory()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            result = memory.approve_memory(
                memory_id,
                approved_by=body.get("approved_by", ""),
                note=body.get("note", ""),
                allow_sensitive_pii=bool(body.get("allow_sensitive_pii", False)),
                pii_acknowledgment_note=body.get("pii_acknowledgment_note", ""),
            )
        except (ValueError, TypeError) as exc:
            if hasattr(exc, "result"):
                return _privacy_error_response(exc)
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), (200 if result["ok"] else 404)

    @app.route("/api/memory/<int:memory_id>/relationships", methods=["GET", "POST"])
    def api_memory_relationships(memory_id: int):
        memory, err = _require_memory()
        if err:
            return err
        if request.method == "GET":
            return jsonify(memory.get_relationships(memory_id))
        body = request.get_json(silent=True) or {}
        try:
            result = memory.add_relationship(
                source_id=memory_id,
                target_id=int(body.get("target_id", 0)),
                relation_type=str(body.get("relation_type", "relates_to")),
                note=str(body.get("note", "")),
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(result), (201 if result["ok"] else 400)

    @app.route("/api/memory/<int:memory_id>/relationships/<int:relationship_id>", methods=["DELETE"])
    def api_memory_delete_relationship(memory_id: int, relationship_id: int):
        memory, err = _require_memory()
        if err:
            return err
        result = memory.remove_relationship(memory_id, relationship_id)
        return jsonify(result), (200 if result["ok"] else 404)

    @app.route("/api/memory/<int:memory_id>/related", methods=["GET"])
    def api_memory_related(memory_id: int):
        memory, err = _require_memory()
        if err:
            return err
        return jsonify(memory.get_related_memories(
            memory_id,
            limit=int(request.args.get("limit", "6")),
            min_similarity=float(request.args.get("min_similarity", "0.12")),
        ))

    @app.route("/api/memory/history", methods=["GET"])
    @app.route("/api/memory/<int:memory_id>/history", methods=["GET"])
    def api_memory_history(memory_id: Optional[int] = None):
        memory, err = _require_memory()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", "50"))
        except ValueError:
            limit = 50
        return jsonify(memory.get_history(memory_id=memory_id, limit=limit))

    @app.route("/api/memory/privacy-audit", methods=["GET"])
    def api_memory_privacy_audit():
        memory, err = _require_memory()
        if err:
            return err
        return jsonify(memory.privacy_audit())

    @app.route("/api/memory/duplicates", methods=["GET"])
    def api_memory_duplicates():
        memory, err = _require_memory()
        if err:
            return err
        try:
            memory_id = int(request.args["memory_id"])
            return jsonify(memory.detect_duplicates(memory_id=memory_id))
        except (KeyError, ValueError):
            matches = []
            seen = set()
            for item in memory.store.list_memories(limit=100):
                for m in memory.detect_duplicates(memory_id=item.memory_id)["matches"]:
                    pair = tuple(sorted((item.memory_id, m["memory_id"])))
                    if pair not in seen:
                        seen.add(pair)
                        matches.append(m)
            matches.sort(key=lambda m: m["similarity"], reverse=True)
            return jsonify({"ok": True, "matches": matches[:40]})

    @app.route("/api/memory/export", methods=["GET"])
    def api_memory_export():
        memory, err = _require_memory()
        if err:
            return err
        fmt = (request.args.get("format") or "json").lower()
        try:
            result = memory.export(fmt)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        if request.args.get("download") == "1":
            if fmt == "json":
                return Response(
                    json.dumps(result["data"], indent=2, ensure_ascii=False),
                    mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=shadow_memory_export.json"},
                )
            if fmt == "markdown":
                return Response(
                    result["markdown"],
                    mimetype="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=shadow_memory_export.md"},
                )
            return send_file(result["path"], as_attachment=True)
        return jsonify(result)

    @app.route("/api/memory/backup", methods=["POST"])
    def api_memory_backup():
        memory, err = _require_memory()
        if err:
            return err
        path = memory.backup()
        return jsonify({"ok": True, "path": str(path), "stats": memory.store.stats()}), 201

    # ------------------------------------------------------------------
    # Phase 07 Real Controlled Auto Learn APIs
    # ------------------------------------------------------------------

    def _require_auto_learn():
        learner = engine.auto_learn
        if learner is None:
            return None, (jsonify({"ok": False, "error": "Auto Learn module is currently inactive."}), 503)
        return learner, None

    @app.route("/api/auto-learn/status", methods=["GET"])
    def api_auto_learn_status():
        learner, err = _require_auto_learn()
        if err:
            return err
        return jsonify(learner.status())

    @app.route("/api/auto-learn/config", methods=["GET", "POST", "PATCH"])
    def api_auto_learn_config():
        learner, err = _require_auto_learn()
        if err:
            return err
        if request.method == "GET":
            return jsonify({"ok": True, "config": learner.config.to_public_dict()})
        body = request.get_json(silent=True) or {}
        allowed = {
            "scheduling_enabled", "interval_minutes", "operating_hours_enabled",
            "start_hour", "end_hour", "allowed_weekdays", "max_topics_per_cycle",
            "require_topic_approval", "max_runs_per_day", "max_docs_per_day",
            "max_requests_per_day", "max_bytes_per_day", "max_vault_items_per_day",
            "max_requests_per_run", "max_bytes_per_run", "max_results_per_topic",
            "min_quality_score", "trusted_domains",
        }
        changes = {k: v for k, v in body.items() if k in allowed}
        if not changes:
            return jsonify({"ok": False, "error": "No valid configuration fields provided."}), 400
        try:
            updated = learner.update_config(changes)
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "config": updated})

    @app.route("/api/auto-learn/pause", methods=["POST"])
    def api_auto_learn_pause():
        learner, err = _require_auto_learn()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        return jsonify(learner.pause(reason=str(body.get("reason") or "Paused by operator")))

    @app.route("/api/auto-learn/resume", methods=["POST"])
    def api_auto_learn_resume():
        learner, err = _require_auto_learn()
        if err:
            return err
        return jsonify(learner.resume())

    @app.route("/api/auto-learn/topics", methods=["GET", "POST"])
    def api_auto_learn_topics():
        learner, err = _require_auto_learn()
        if err:
            return err
        if request.method == "GET":
            return jsonify({"items": learner.list_topics()})
        body = request.get_json(silent=True) or {}
        try:
            topic = learner.add_topic(
                query=str(body.get("query", "")),
                approved=bool(body.get("approved", False)),
                approved_by=str(body.get("approved_by", "")),
                category=str(body.get("category", "research")),
                tags=body.get("tags") or [],
                interval_minutes=body.get("interval_minutes"),
                max_results=body.get("max_results"),
                enabled=bool(body.get("enabled", True)),
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "topic": topic.to_dict()}), 201

    @app.route("/api/auto-learn/topics/<int:topic_id>", methods=["GET", "PATCH", "DELETE"])
    def api_auto_learn_topic_detail(topic_id: int):
        learner, err = _require_auto_learn()
        if err:
            return err
        if request.method == "DELETE":
            deleted = learner.delete_topic(topic_id)
            return jsonify({"ok": deleted}), (200 if deleted else 404)
        topic = learner.storage.get_topic(topic_id)
        if topic is None:
            return jsonify({"ok": False, "error": "Research topic not found."}), 404
        if request.method == "GET":
            return jsonify({"ok": True, "topic": topic.to_dict()})
        body = request.get_json(silent=True) or {}
        allowed = {"query", "category", "tags", "interval_minutes", "max_results", "enabled", "approved", "approved_by"}
        changes = {k: v for k, v in body.items() if k in allowed}
        if not changes:
            return jsonify({"ok": False, "error": "No updatable fields provided."}), 400
        try:
            updated = learner.update_topic(topic_id, changes)
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "topic": updated.to_dict() if updated else None})

    @app.route("/api/auto-learn/topics/<int:topic_id>/approve", methods=["POST"])
    def api_auto_learn_topic_approve(topic_id: int):
        learner, err = _require_auto_learn()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            topic = learner.approve_topic(topic_id, str(body.get("approved_by", "")))
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "topic": topic.to_dict() if topic else None}), (200 if topic else 404)

    @app.route("/api/auto-learn/run", methods=["POST"])
    def api_auto_learn_run():
        learner, err = _require_auto_learn()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            result = learner.run_cycle(
                trigger="manual",
                topic_id=body.get("topic_id"),
                query=str(body.get("query") or "").strip() or None,
                approved_by=str(body.get("approved_by") or "").strip(),
                max_topics=body.get("max_topics"),
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        code = 200 if result.get("status") != "busy" else 409
        return jsonify(result), code

    @app.route("/api/auto-learn/history", methods=["GET"])
    def api_auto_learn_history():
        learner, err = _require_auto_learn()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", "50"))
        except ValueError:
            limit = 50
        return jsonify(learner.history(limit=limit))

    @app.route("/api/auto-learn/items", methods=["GET"])
    def api_auto_learn_items():
        learner, err = _require_auto_learn()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", "80"))
        except ValueError:
            limit = 80
        return jsonify({"items": [i.to_dict() for i in learner.storage.list_items(limit=limit)]})

    # ------------------------------------------------------------------
    # Phase 08 Real Code Intelligence & DARK EVOLUTION Integration APIs
    # ------------------------------------------------------------------

    def _require_code_intel():
        ci = engine.code_intelligence
        if ci is None:
            return None, (jsonify({"ok": False, "error": "Code Intelligence module is currently inactive."}), 503)
        return ci, None

    @app.route("/api/code/status", methods=["GET"])
    def api_code_status():
        ci, err = _require_code_intel()
        if err:
            return err
        return jsonify(ci.status())

    @app.route("/api/code/structure", methods=["GET"])
    def api_code_structure():
        ci, err = _require_code_intel()
        if err:
            return err
        return jsonify(ci.scan_project())

    @app.route("/api/code/dependencies", methods=["GET"])
    def api_code_dependencies():
        ci, err = _require_code_intel()
        if err:
            return err
        return jsonify(ci.inspect_dependencies())

    @app.route("/api/code/read", methods=["GET"])
    def api_code_read():
        ci, err = _require_code_intel()
        if err:
            return err
        path = request.args.get("path", "")
        try:
            return jsonify(ci.read_source(path))
        except FileNotFoundError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/code/analyze", methods=["POST"])
    def api_code_analyze():
        ci, err = _require_code_intel()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            if body.get("path"):
                return jsonify(ci.analyze_file(str(body["path"])))
            content = body.get("content", "")
            if not isinstance(content, str):
                return jsonify({"ok": False, "error": "Provide a file 'path' or string 'content'."}), 400
            return jsonify(ci.analyze_snippet(
                content=content,
                language=str(body.get("language") or "python"),
                filename=str(body.get("filename") or "snippet.py"),
            ))
        except FileNotFoundError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/code/docs", methods=["GET"])
    def api_code_docs():
        ci, err = _require_code_intel()
        if err:
            return err
        try:
            return jsonify(ci.generate_documentation(request.args.get("path", "")))
        except FileNotFoundError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/code/tests", methods=["GET"])
    def api_code_tests():
        ci, err = _require_code_intel()
        if err:
            return err
        try:
            return jsonify(ci.recommend_tests(request.args.get("path", "")))
        except FileNotFoundError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/code/proposals", methods=["GET", "POST"])
    def api_code_proposals():
        ci, err = _require_code_intel()
        if err:
            return err
        if request.method == "GET":
            return jsonify({"items": [p.to_dict() for p in ci.storage.list_proposals(limit=50)]})
        body = request.get_json(silent=True) or {}
        try:
            result = ci.propose_change(
                rel_path=str(body.get("path", "")),
                new_content=str(body.get("new_content", "")),
                rationale=str(body.get("rationale", "")),
                actor=str(body.get("actor") or "operator"),
            )
            return jsonify(result), (201 if result.get("ok") else 400)
        except FileNotFoundError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/code/proposals/<int:proposal_id>/approve", methods=["POST"])
    def api_code_proposal_approve(proposal_id: int):
        ci, err = _require_code_intel()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            res = ci.approve_change(proposal_id, str(body.get("approved_by", "")))
            return jsonify(res), (200 if res.get("ok") else 404)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/code/proposals/<int:proposal_id>/reject", methods=["POST"])
    def api_code_proposal_reject(proposal_id: int):
        ci, err = _require_code_intel()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        res = ci.reject_change(
            proposal_id,
            actor=str(body.get("actor") or "operator"),
            reason=str(body.get("reason") or ""),
        )
        return jsonify(res), (200 if res.get("ok") else 404)

    @app.route("/api/code/proposals/<int:proposal_id>/apply", methods=["POST"])
    def api_code_proposal_apply(proposal_id: int):
        ci, err = _require_code_intel()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            res = ci.apply_change(
                proposal_id,
                run_tests=bool(body.get("run_tests", False)),
                test_args=body.get("test_args"),
                approved_by=str(body.get("approved_by") or ""),
            )
            return jsonify(res), (200 if res.get("ok") else 409)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/code/proposals/<int:proposal_id>/rollback", methods=["POST"])
    def api_code_proposal_rollback(proposal_id: int):
        ci, err = _require_code_intel()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        res = ci.rollback_change(proposal_id, actor=str(body.get("actor") or "operator"))
        return jsonify(res), (200 if res.get("ok") else 409)

    @app.route("/api/code/reports", methods=["GET"])
    def api_code_reports():
        ci, err = _require_code_intel()
        if err:
            return err
        return jsonify({"items": [r.to_dict() for r in ci.storage.list_reports(limit=50)]})

    @app.route("/api/code/execute", methods=["POST"])
    def api_code_execute():
        ci, err = _require_code_intel()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        try:
            res = ci.run_restricted_command(
                args=body.get("args") or [],
                approved_by=str(body.get("approved_by") or ""),
                timeout_s=body.get("timeout_s"),
            )
            return jsonify(res)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    # ------------------------------------------------------------------
    # Phase 10 Dark Evolution — Controlled Self-Improvement Proposal APIs
    # ------------------------------------------------------------------

    def _require_dark_evolution():
        de = engine.dark_evolution
        if de is None:
            return None, (
                jsonify({"ok": False, "error": "Dark Evolution module is currently inactive."}),
                503,
            )
        return de, None

    def _evo_body() -> dict:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def _evo_exc(exc: Exception):
        if isinstance(exc, ProtectedPathError):
            return jsonify({"ok": False, "error": str(exc), "blocked": True}), 403
        if isinstance(exc, FileNotFoundError):
            return jsonify({"ok": False, "error": str(exc)}), 404
        if isinstance(exc, ValueError):
            return jsonify({"ok": False, "error": str(exc)}), 400
        raise exc

    def _evo_logical(result: dict, ok_code: int = 200):
        """Map a logical service failure to 404 (missing proposal) or 409 (gate violation)."""
        if result.get("ok"):
            return jsonify(result), ok_code
        msg = str(result.get("error") or "")
        return jsonify(result), (404 if "not found" in msg.lower() else 409)

    @app.route("/api/evolution/status", methods=["GET"])
    def api_evolution_status():
        de, err = _require_dark_evolution()
        if err:
            return err
        return jsonify(de.status())

    @app.route("/api/evolution/config", methods=["GET"])
    def api_evolution_config():
        de, err = _require_dark_evolution()
        if err:
            return err
        cfg = de.config.to_public_dict()
        cfg["protected_patterns"] = list(MANDATORY_PROTECTED_PATTERNS) + list(de.config.protected_paths)
        return jsonify({"ok": True, "config": cfg})

    @app.route("/api/evolution/scan", methods=["POST"])
    def api_evolution_scan():
        de, err = _require_dark_evolution()
        if err:
            return err
        body = _evo_body()
        try:
            result = de.scan_project(actor=str(body.get("actor") or "operator"))
        except Exception as exc:  # pragma: no cover - mapped by helper
            return _evo_exc(exc)
        return jsonify(result), 201

    @app.route("/api/evolution/scan/latest", methods=["GET"])
    def api_evolution_scan_latest():
        de, err = _require_dark_evolution()
        if err:
            return err
        return jsonify(de.latest_scan())

    @app.route("/api/evolution/findings", methods=["GET"])
    def api_evolution_findings():
        de, err = _require_dark_evolution()
        if err:
            return err
        scan_id = request.args.get("scan_id")
        try:
            sid = int(scan_id) if scan_id not in (None, "") else None
        except ValueError:
            return jsonify({"ok": False, "error": "scan_id must be an integer."}), 400
        auto_raw = str(request.args.get("auto_patchable", "")).strip().lower()
        auto_patchable = True if auto_raw in ("1", "true", "yes") else (False if auto_raw in ("0", "false", "no") else None)
        try:
            limit = int(request.args.get("limit", "500"))
        except ValueError:
            limit = 500
        return jsonify(
            de.list_findings(
                scan_id=sid,
                category=request.args.get("category") or None,
                severity=request.args.get("severity") or None,
                file_path=request.args.get("file_path") or None,
                auto_patchable=auto_patchable,
                limit=limit,
            )
        )

    @app.route("/api/evolution/scan/<int:scan_id>/findings/<path:fingerprint>/propose", methods=["POST"])
    def api_evolution_finding_propose(scan_id: int, fingerprint: str):
        de, err = _require_dark_evolution()
        if err:
            return err
        body = _evo_body()
        try:
            result = de.propose_from_finding(scan_id, fingerprint, actor=str(body.get("actor") or "operator"))
        except Exception as exc:
            return _evo_exc(exc)
        if not result.get("ok"):
            msg = str(result.get("error") or "")
            return jsonify(result), (404 if "not found" in msg.lower() else 400)
        return jsonify(result), (200 if result.get("deduplicated") else 201)

    @app.route("/api/evolution/proposals", methods=["GET", "POST"])
    def api_evolution_proposals():
        de, err = _require_dark_evolution()
        if err:
            return err
        if request.method == "GET":
            try:
                limit = int(request.args.get("limit", "60"))
            except ValueError:
                limit = 60
            return jsonify(
                de.list_proposals(
                    limit=limit,
                    status=request.args.get("status") or None,
                    category=request.args.get("category") or None,
                )
            )
        body = _evo_body()
        try:
            if body.get("fingerprint"):
                scan_id = int(body.get("scan_id") or 0)
                result = de.propose_from_finding(
                    scan_id, str(body["fingerprint"]), actor=str(body.get("actor") or "operator")
                )
                if not result.get("ok"):
                    return jsonify(result), 400
                return jsonify(result), (200 if result.get("deduplicated") else 201)
            result = de.propose_manual_change(
                rel_path=str(body.get("path", "")),
                new_content=body.get("new_content", ""),
                explanation=str(body.get("explanation") or ""),
                rationale=str(body.get("rationale") or ""),
                actor=str(body.get("actor") or "operator"),
                category=str(body.get("category") or "manual"),
            )
            return jsonify(result), (201 if result.get("ok") else 400)
        except Exception as exc:
            return _evo_exc(exc)

    @app.route("/api/evolution/proposals/<int:proposal_id>", methods=["GET"])
    def api_evolution_proposal_detail(proposal_id: int):
        de, err = _require_dark_evolution()
        if err:
            return err
        result = de.get_proposal(proposal_id)
        return jsonify(result), (200 if result.get("ok") else 404)

    @app.route("/api/evolution/proposals/<int:proposal_id>/approve", methods=["POST"])
    def api_evolution_proposal_approve(proposal_id: int):
        de, err = _require_dark_evolution()
        if err:
            return err
        body = _evo_body()
        try:
            result = de.approve_proposal(proposal_id, str(body.get("approved_by") or ""))
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return _evo_logical(result)

    @app.route("/api/evolution/proposals/<int:proposal_id>/reject", methods=["POST"])
    def api_evolution_proposal_reject(proposal_id: int):
        de, err = _require_dark_evolution()
        if err:
            return err
        body = _evo_body()
        result = de.reject_proposal(
            proposal_id,
            actor=str(body.get("actor") or body.get("approved_by") or "operator"),
            reason=str(body.get("reason") or ""),
        )
        return _evo_logical(result)

    @app.route("/api/evolution/proposals/<int:proposal_id>/test", methods=["POST"])
    def api_evolution_proposal_test(proposal_id: int):
        de, err = _require_dark_evolution()
        if err:
            return err
        body = _evo_body()
        try:
            result = de.run_isolated_tests(
                proposal_id, actor=str(body.get("actor") or body.get("approved_by") or "operator")
            )
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return _evo_logical(result)

    @app.route("/api/evolution/proposals/<int:proposal_id>/compare", methods=["POST"])
    def api_evolution_proposal_compare(proposal_id: int):
        de, err = _require_dark_evolution()
        if err:
            return err
        body = _evo_body()
        result = de.compare_proposal(proposal_id, actor=str(body.get("actor") or "operator"))
        return _evo_logical(result)

    @app.route("/api/evolution/proposals/<int:proposal_id>/deploy", methods=["POST"])
    def api_evolution_proposal_deploy(proposal_id: int):
        de, err = _require_dark_evolution()
        if err:
            return err
        body = _evo_body()
        try:
            result = de.deploy_proposal(proposal_id, str(body.get("deployed_by") or ""))
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return _evo_exc(exc)
        return _evo_logical(result)

    @app.route("/api/evolution/proposals/<int:proposal_id>/rollback", methods=["POST"])
    def api_evolution_proposal_rollback(proposal_id: int):
        de, err = _require_dark_evolution()
        if err:
            return err
        body = _evo_body()
        try:
            result = de.rollback_proposal(proposal_id, actor=str(body.get("actor") or "operator"))
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return _evo_exc(exc)
        return _evo_logical(result)

    @app.route("/api/evolution/proposals/<int:proposal_id>/report", methods=["GET"])
    def api_evolution_proposal_report(proposal_id: int):
        de, err = _require_dark_evolution()
        if err:
            return err
        result = de.get_change_report(proposal_id)
        return jsonify(result), (200 if result.get("ok") else 404)

    @app.route("/api/evolution/reports", methods=["GET"])
    def api_evolution_reports():
        de, err = _require_dark_evolution()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", "100"))
        except ValueError:
            limit = 100
        proposal_id = request.args.get("proposal_id")
        pid = None
        if proposal_id not in (None, ""):
            try:
                pid = int(proposal_id)
            except ValueError:
                return jsonify({"ok": False, "error": "proposal_id must be an integer."}), 400
        return jsonify(de.list_reports(limit=limit, proposal_id=pid))

    @app.route("/api/evolution/history", methods=["GET"])
    def api_evolution_history():
        de, err = _require_dark_evolution()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", "200"))
        except ValueError:
            limit = 200
        proposal_id = request.args.get("proposal_id")
        pid = None
        if proposal_id not in (None, ""):
            try:
                pid = int(proposal_id)
            except ValueError:
                return jsonify({"ok": False, "error": "proposal_id must be an integer."}), 400
        return jsonify(
            de.history(
                limit=limit,
                event_type=request.args.get("event_type") or None,
                proposal_id=pid,
            )
        )

    @app.route("/api/evolution/deployments", methods=["GET"])
    def api_evolution_deployments():
        de, err = _require_dark_evolution()
        if err:
            return err
        try:
            limit = int(request.args.get("limit", "50"))
        except ValueError:
            limit = 50
        return jsonify(de.list_deployments(limit=limit))

    @app.route("/api/evolution/snapshots", methods=["GET"])
    def api_evolution_snapshots():
        de, err = _require_dark_evolution()
        if err:
            return err
        return jsonify(de.list_snapshots(limit=20))

    @app.route("/api/evolution/report", methods=["GET"])
    def api_evolution_report():
        de = engine.dark_evolution
        if de is not None:
            report = de.evolution_report()
            ci = engine.code_intelligence
            report["code_intelligence"] = ci.evolution_report() if ci is not None else None
            return jsonify(report)
        ci, err = _require_code_intel()
        if err:
            return err
        return jsonify(ci.evolution_report())

    @app.route("/api/evolution/snapshot", methods=["POST"])
    def api_evolution_snapshot():
        de = engine.dark_evolution
        if de is not None:
            body = _evo_body()
            try:
                result = de.record_snapshot(actor=str(body.get("actor") or "operator"))
            except Exception as exc:
                return _evo_exc(exc)
            return jsonify(result), 201
        ci, err = _require_code_intel()
        if err:
            return err
        body = _evo_body()
        return jsonify(ci.record_evolution_snapshot(actor=str(body.get("actor") or "operator"))), 201

    # ------------------------------------------------------------------
    # Phase 11 DARCK ASCENSION CHAT — Own Full-Featured Chat APIs
    # ------------------------------------------------------------------

    def _require_chat():
        chat = engine.ascension_chat
        if chat is None:
            return None, (jsonify({"ok": False, "error": "Az Ascension Chat modul jelenleg nem aktív."}), 503)
        return chat, None

    def _chat_body() -> dict:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def _chat_error(exc: Exception):
        if isinstance(exc, FileNotFoundError):
            return jsonify({"ok": False, "error": str(exc)}), 404
        if isinstance(exc, ValueError):
            return jsonify({"ok": False, "error": str(exc)}), 400
        if isinstance(exc, ProviderError):
            return jsonify({
                "ok": False, "error": exc.message, "code": exc.code, "provider_status": exc.status,
            }), 502
        engine.logger.error("ascension_chat", "Chat API unexpected error", error=exc)
        return jsonify({
            "ok": False, "error": "Váratlan szerverhiba történt a chat kérés feldolgozása közben.",
        }), 500

    def _chat_int(name: str, source, default: int) -> int:
        try:
            return int(source.get(name, default))
        except (TypeError, ValueError):
            return default

    def _chat_cid(raw):
        if raw in (None, ""):
            return None, None
        try:
            return int(raw), None
        except (TypeError, ValueError):
            return None, (jsonify({"ok": False, "error": "Érvénytelen conversation_id."}), 400)

    def _sse(event: str, data: dict) -> str:
        payload = json.dumps(data, ensure_ascii=False, default=str)
        return f"event: {event}\ndata: {payload}\n\n"

    @app.route("/api/chat/status", methods=["GET"])
    def api_chat_status():
        chat, err = _require_chat()
        if err:
            return err
        return jsonify(chat.status())

    @app.route("/api/chat/models", methods=["GET"])
    def api_chat_models():
        chat, err = _require_chat()
        if err:
            return err
        return jsonify(chat.models_payload())

    @app.route("/api/chat/model-availability", methods=["GET"])
    def api_chat_model_availability():
        """Report which chat providers/models are configured and available.

        Checks OpenRouter against either DNC_OPENROUTER_API_KEY or
        OPENROUTER_API_KEY (whichever is set). Never exposes raw API keys.
        """
        chat, err = _require_chat()
        if err:
            return err

        providers = chat.models_payload().get("providers", [])
        availability = []
        for p in providers:
            pid = p.get("id")
            configured = bool(p.get("configured"))
            # Re-derive configured state from env so DNC_/bare OPENROUTER_API_KEY
            # both count, without exposing the key itself.
            if pid == "openrouter":
                key = (
                    os.environ.get("DNC_OPENROUTER_API_KEY", "")
                    or os.environ.get("OPENROUTER_API_KEY", "")
                ).strip()
                configured = bool(key)
            availability.append({
                "id": pid,
                "label": p.get("label"),
                "kind": p.get("kind"),
                "enabled": bool(p.get("enabled")),
                "requires_api_key": bool(p.get("requires_api_key")),
                "configured": configured,
                "available": bool(p.get("available")) or (configured and bool(p.get("enabled"))),
                "default_model": p.get("default_model"),
                "models": p.get("models", []),
            })
        return jsonify({
            "ok": True,
            "default_provider": chat.config.default_provider,
            "default_model": chat.config.default_model,
            "free_only": not bool(engine.config.allow_paid_apis),
            "providers": availability,
        })

    @app.route("/api/chat/voice/status", methods=["GET"])
    def api_chat_voice_status():
        chat, err = _require_chat()
        if err:
            return err
        return jsonify({"ok": True, **chat.voice_info()})

    @app.route("/api/chat/conversations", methods=["GET", "POST"])
    def api_chat_conversations():
        chat, err = _require_chat()
        if err:
            return err
        if request.method == "GET":
            limit = max(1, min(_chat_int("limit", request.args, 60), 200))
            offset = max(0, _chat_int("offset", request.args, 0))
            return jsonify(chat.list_conversations(
                query=request.args.get("q") or None, limit=limit, offset=offset,
            ))
        body = _chat_body()
        try:
            res = chat.create_conversation(
                title=body.get("title"),
                provider=body.get("provider") or None,
                model=body.get("model") or None,
                mode=body.get("mode") or "chat",
            )
        except Exception as exc:
            return _chat_error(exc)
        return jsonify(res), 201

    @app.route("/api/chat/conversations/<int:conversation_id>", methods=["GET", "PATCH", "DELETE"])
    def api_chat_conversation_detail(conversation_id: int):
        chat, err = _require_chat()
        if err:
            return err
        if request.method == "GET":
            try:
                return jsonify(chat.get_conversation(conversation_id))
            except Exception as exc:
                return _chat_error(exc)
        if request.method == "DELETE":
            try:
                return jsonify(chat.delete_conversation(conversation_id))
            except Exception as exc:
                return _chat_error(exc)
        body = _chat_body()
        allowed = ("title", "pinned", "archived", "provider", "model", "mode")
        fields = {k: body.get(k) for k in allowed if k in body}
        if not fields:
            return jsonify({"ok": False, "error": "Nincs frissíthető mező."}), 400
        try:
            res = chat.update_conversation(conversation_id, **fields)
        except Exception as exc:
            return _chat_error(exc)
        return jsonify(res)

    @app.route("/api/chat/conversations/<int:conversation_id>/messages", methods=["POST"])
    def api_chat_send_message(conversation_id: int):
        chat, err = _require_chat()
        if err:
            return err
        body = _chat_body()
        attachment_ids = body.get("attachment_ids") or []
        if not isinstance(attachment_ids, list):
            return jsonify({"ok": False, "error": "Az attachment_ids egy lista legyen."}), 400
        content = body.get("content", "")
        if content is None:
            content = ""
        if not isinstance(content, str):
            return jsonify({"ok": False, "error": "A content szöveg legyen."}), 400
        try:
            res = chat.send_message(
                conversation_id,
                content,
                provider=body.get("provider") or None,
                model=body.get("model") or None,
                attachment_ids=attachment_ids,
                mode=body.get("mode") or None,
                actor=str(body.get("actor") or "operator"),
            )
        except Exception as exc:
            return _chat_error(exc)
        return jsonify(res), (201 if res.get("kind") == "run" else 200)

    @app.route("/api/chat/runs/<run_id>/stream", methods=["GET"])
    def api_chat_run_stream(run_id: str):
        chat, err = _require_chat()
        if err:
            return err
        if chat.storage.get_run(run_id) is None:
            return jsonify({"ok": False, "error": f"A(z) '{run_id}' válaszfutam nem található."}), 404
        generator = chat.stream_run(run_id)

        def _generate():
            try:
                for event, data in generator:
                    yield _sse(event, data if isinstance(data, dict) else {"data": data})
            except GeneratorExit:
                # Client disconnected mid-stream: closing our generator runs stream_run's
                # finally block which asks the worker to cancel cooperatively.
                try:
                    generator.close()
                except Exception:
                    pass
                raise
            except Exception as exc:  # pragma: no cover - defensive
                engine.logger.error("ascension_chat", "SSE stream error", error=exc)
                yield _sse("error", {
                    "ok": False, "error": "A stream feldolgozása közben hiba történt.",
                    "run": {"run_id": run_id, "status": "error"},
                })

        resp = Response(_generate(), mimetype="text/event-stream")
        resp.headers["Cache-Control"] = "no-cache, no-transform"
        resp.headers["X-Accel-Buffering"] = "no"
        resp.headers["Connection"] = "keep-alive"
        return resp

    @app.route("/api/chat/runs/<run_id>/cancel", methods=["POST"])
    def api_chat_run_cancel(run_id: str):
        chat, err = _require_chat()
        if err:
            return err
        try:
            return jsonify(chat.cancel_run(run_id))
        except Exception as exc:
            return _chat_error(exc)

    @app.route("/api/chat/messages/<int:message_id>/regenerate", methods=["POST"])
    def api_chat_message_regenerate(message_id: int):
        chat, err = _require_chat()
        if err:
            return err
        body = _chat_body()
        try:
            res = chat.regenerate_message(
                message_id,
                provider=body.get("provider") or None,
                model=body.get("model") or None,
                actor=str(body.get("actor") or "operator"),
            )
        except Exception as exc:
            return _chat_error(exc)
        return jsonify(res)

    @app.route("/api/chat/messages/<int:message_id>/save", methods=["POST"])
    def api_chat_message_save(message_id: int):
        chat, err = _require_chat()
        if err:
            return err
        body = _chat_body()
        try:
            res = chat.save_message(
                message_id,
                str(body.get("target") or ""),
                title=body.get("title") or None,
                actor=str(body.get("actor") or "operator"),
            )
        except Exception as exc:
            return _chat_error(exc)
        return jsonify(res), (200 if res.get("ok") else 409)

    @app.route("/api/chat/uploads", methods=["POST"])
    def api_chat_upload():
        chat, err = _require_chat()
        if err:
            return err
        if "file" not in request.files:
            return jsonify({"ok": False, "error": "Hiányzó 'file' mező a feltöltéshez."}), 400
        f = request.files["file"]
        filename = f.filename or "file"
        max_bytes = int(chat.config.max_upload_bytes)
        data = f.read(max_bytes + 1)
        cid, cid_err = _chat_cid(request.form.get("conversation_id"))
        if cid_err:
            return cid_err
        client_ip = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or request.remote_addr
            or "127.0.0.1"
        )
        try:
            res = chat.create_attachment(filename, data, conversation_id=cid, client_ip=client_ip)
        except Exception as exc:
            return _chat_error(exc)
        return jsonify(res), 201

    @app.route("/api/chat/attachments/<int:attachment_id>/content", methods=["GET"])
    def api_chat_attachment_content(attachment_id: int):
        chat, err = _require_chat()
        if err:
            return err
        try:
            path, att = chat.get_attachment_file(attachment_id)
        except Exception as exc:
            return _chat_error(exc)
        is_image = att.get("kind") == "image"
        resp = send_file(
            str(path),
            mimetype=att.get("mime") or "application/octet-stream",
            as_attachment=not is_image,
            download_name=att.get("filename") or f"attachment-{attachment_id}",
            conditional=True,
            max_age=0,
        )
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox"
        )
        resp.headers["Cache-Control"] = "private, no-store"
        return resp

    @app.route("/api/chat/attachments/<int:attachment_id>", methods=["DELETE"])
    def api_chat_attachment_delete(attachment_id: int):
        chat, err = _require_chat()
        if err:
            return err
        try:
            return jsonify(chat.delete_unlinked_attachment(attachment_id))
        except Exception as exc:
            return _chat_error(exc)

    @app.route("/api/chat/attachments/<int:attachment_id>/vision", methods=["POST"])
    def api_chat_attachment_vision(attachment_id: int):
        chat, err = _require_chat()
        if err:
            return err
        body = _chat_body()
        try:
            res = chat.vision_analyze_attachment(
                attachment_id,
                prompt=body.get("prompt") or None,
                provider=body.get("provider") or None,
                model=body.get("model") or None,
            )
        except Exception as exc:
            return _chat_error(exc)
        return jsonify(res)

    @app.route("/api/chat/oracle", methods=["POST"])
    def api_chat_oracle():
        chat, err = _require_chat()
        if err:
            return err
        body = _chat_body()
        cid, cid_err = _chat_cid(body.get("conversation_id"))
        if cid_err:
            return cid_err
        try:
            res = chat.oracle_consult(
                str(body.get("query") or ""),
                provider=body.get("provider") or None,
                model=body.get("model") or None,
                conversation_id=cid,
                save_to_chat=bool(body.get("save_to_chat", False)),
                actor=str(body.get("actor") or "operator"),
            )
        except Exception as exc:
            return _chat_error(exc)
        return jsonify(res)

    @app.route("/api/chat/ghost/tasks", methods=["GET", "POST"])
    def api_chat_ghost_tasks():
        chat, err = _require_chat()
        if err:
            return err
        if request.method == "GET":
            cid, cid_err = _chat_cid(request.args.get("conversation_id"))
            if cid_err:
                return cid_err
            limit = max(1, min(_chat_int("limit", request.args, 30), 100))
            return jsonify(chat.list_ghost_tasks(conversation_id=cid, limit=limit))
        body = _chat_body()
        cid, cid_err = _chat_cid(body.get("conversation_id"))
        if cid_err:
            return cid_err
        meta = {}
        for key in ("provider", "model", "variables", "iterations", "target", "seed"):
            if body.get(key) not in (None, ""):
                meta[key] = body.get(key)
        try:
            res = chat.start_ghost_task(
                str(body.get("goal") or ""),
                conversation_id=cid,
                kind=body.get("kind") or "auto",
                created_by=str(body.get("actor") or "operator"),
                metadata=meta,
            )
        except Exception as exc:
            return _chat_error(exc)
        return jsonify(res), 201

    @app.route("/api/chat/ghost/tasks/<int:task_id>", methods=["GET"])
    def api_chat_ghost_task_detail(task_id: int):
        chat, err = _require_chat()
        if err:
            return err
        try:
            return jsonify(chat.get_ghost_task(task_id))
        except Exception as exc:
            return _chat_error(exc)

    @app.route("/api/chat/ghost/tasks/<int:task_id>/cancel", methods=["POST"])
    def api_chat_ghost_task_cancel(task_id: int):
        chat, err = _require_chat()
        if err:
            return err
        try:
            return jsonify(chat.cancel_ghost_task(task_id))
        except Exception as exc:
            return _chat_error(exc)

    @app.route("/api/chat/simulations", methods=["GET", "POST"])
    def api_chat_simulations():
        chat, err = _require_chat()
        if err:
            return err
        if request.method == "GET":
            cid, cid_err = _chat_cid(request.args.get("conversation_id"))
            if cid_err:
                return cid_err
            limit = max(1, min(_chat_int("limit", request.args, 30), 100))
            return jsonify(chat.list_simulations(conversation_id=cid, limit=limit))
        body = _chat_body()
        cid, cid_err = _chat_cid(body.get("conversation_id"))
        if cid_err:
            return cid_err
        try:
            res = chat.run_simulation(
                str(body.get("scenario") or ""),
                body.get("variables"),
                iterations=body.get("iterations", 2000),
                target=body.get("target"),
                seed=body.get("seed"),
                conversation_id=cid,
                post_to_chat=bool(body.get("post_to_chat", False)),
                created_by=str(body.get("actor") or "operator"),
            )
        except Exception as exc:
            return _chat_error(exc)
        return jsonify(res), 201

    @app.route("/api/chat/simulations/<int:simulation_id>", methods=["GET"])
    def api_chat_simulation_detail(simulation_id: int):
        chat, err = _require_chat()
        if err:
            return err
        try:
            return jsonify(chat.get_simulation(simulation_id))
        except Exception as exc:
            return _chat_error(exc)

    @app.errorhandler(500)
    def handle_internal_error(err):
        engine.logger.error("web.flask", "Unhandled server error", error=err)
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Internal server error"}), 500
        return "Internal Server Error", 500

    return app


def _should_start_engine() -> bool:
    """Avoid double engine startup when Flask debug reloader spawns a parent process."""
    if os.environ.get("FLASK_DEBUG") == "1" and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return False
    return True


_default_engine = NeuralCoreEngine(config=load_config())
app = create_app(engine=_default_engine, auto_start=_should_start_engine())


def _graceful_exit(*_args) -> None:
    if _default_engine.is_running:
        _default_engine.shutdown()


atexit.register(_graceful_exit)


if __name__ == "__main__":
    def _signal_handler(signum, _frame):
        _graceful_exit()
        sys.exit(0)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _signal_handler)
        except (ValueError, OSError):
            pass

    app.run(
        host=_default_engine.config.host,
        port=_default_engine.config.port,
        debug=False,
        use_reloader=False,
    )
