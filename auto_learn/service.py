"""
DARCK NEURAL CORE — Controlled Auto Learn Service (Phase 07)
Collects, processes, validates and stores permitted PUBLIC information on a user-controlled
schedule. Never retrains the AI model, never executes downloaded code, never bypasses
website restrictions, and enforces daily/per-run resource and network limits.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from core.event_bus import EventBus
from core.logging_system import StructuredLogger
from deep_reader.analyzer import compute_content_hash
from deep_reader.validation import sanitize_filename
from web_hunter.security import validate_url

from .models import (
    LearnedItem,
    LearningConfig,
    LearningRun,
    ResearchTopic,
    is_within_operating_hours,
    load_learning_config,
    save_learning_config,
    utc_now_iso,
    utc_today,
)
from .quality import evaluate_source
from .storage import AutoLearnStorage

_TASK_NAME = "auto_learn.scheduled_cycle"
_EXT_BY_CONTENT_TYPE = {
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "application/json": ".json",
    "text/csv": ".csv",
}
_SUPPORTED_EXTS = frozenset({".html", ".htm", ".txt", ".md", ".json", ".csv"})


@dataclass
class _CycleBudget:
    requests: int = 0
    bytes_downloaded: int = 0
    documents: int = 0
    vault_items: int = 0


class AutoLearnService:
    """Modular, interruptible, budget-limited public-information learning scheduler."""

    def __init__(
        self,
        config: Optional[LearningConfig] = None,
        storage: Optional[AutoLearnStorage] = None,
        hunter: Any = None,
        reader: Any = None,
        vault: Any = None,
        event_bus: Optional[EventBus] = None,
        logger: Optional[StructuredLogger] = None,
        scheduler: Any = None,
        clock: Optional[Callable[[], datetime]] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._cycle_lock = threading.Lock()
        self.config = config or load_learning_config()
        self.config.validate()
        self.storage = storage if storage is not None else AutoLearnStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.hunter = hunter
        self.reader = reader
        self.vault = vault
        self.event_bus = event_bus
        self.logger = logger
        self.scheduler = scheduler
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._interrupt = threading.Event()
        self._task_id: Optional[str] = None
        self._last_error: Optional[str] = None
        self._recovered_runs = 0
        self._started = False

        # Restore persisted pause state (survives engine restart)
        if self.storage.get_state("paused", "0") == "1":
            self._interrupt.set()

    # ---------------- Events / Logging ----------------

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "auto_learn", message, context=ctx, error=error)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(topic, payload, source="auto_learn")

    # ---------------- Lifecycle / Scheduling ----------------

    @property
    def paused(self) -> bool:
        return self.storage.get_state("paused", "0") == "1"

    @property
    def scheduled(self) -> bool:
        with self._lock:
            return self._task_id is not None

    def start(self) -> Dict[str, Any]:
        """Restore state, recover interrupted runs, and start user-enabled scheduling."""
        with self._lock:
            self._started = True
            recovered = self.recover_stale_runs()
            if not self.paused:
                self._interrupt.clear()
            self.reschedule()
            return {
                "ok": True,
                "recovered_runs": recovered,
                "scheduled": self._task_id is not None,
                "paused": self.paused,
            }

    def stop(self) -> None:
        """Interrupt any active cycle and cancel the recurring scheduler task."""
        self._interrupt.set()
        with self._lock:
            self._started = False
            self._cancel_task()
        self._log("INFO", "Auto Learn stopped; recurring schedule cancelled")

    def close(self) -> None:
        self.stop()
        if self._owns_storage:
            self.storage.close()

    def recover_stale_runs(self) -> int:
        """Mark runs left in 'running' state after a crash/restart as interrupted."""
        stale = [r for r in self.storage.list_runs(limit=200) if r.status == "running"]
        for run in stale:
            self.storage.finish_run(
                run.run_id,
                {
                    "status": "interrupted",
                    "finished_at": utc_now_iso(),
                    "message": "Recovered after service restart; incomplete cycle marked interrupted.",
                },
            )
        if stale:
            self._recovered_runs += len(stale)
            self._log("WARNING", f"Recovered {len(stale)} interrupted learning run(s)")
            self._emit("auto_learn.recovered", {"runs": [r.run_id for r in stale]})
        return len(stale)

    def _cancel_task(self) -> None:
        if self._task_id is not None and self.scheduler is not None:
            try:
                self.scheduler.cancel(self._task_id)
            except Exception as exc:
                self._log("WARNING", "Could not cancel scheduled task", error=exc)
        self._task_id = None

    def reschedule(self) -> None:
        """Apply current config to the recurring core scheduler task."""
        with self._lock:
            self._cancel_task()
            if not self._started or self.paused or not self.config.scheduling_enabled:
                return
            if self.scheduler is None:
                self._log("WARNING", "Core scheduler unavailable; recurring Auto Learn disabled")
                return
            try:
                self._task_id = self.scheduler.schedule_interval(
                    name=_TASK_NAME,
                    fn=self._scheduled_tick,
                    interval_s=float(self.config.interval_minutes) * 60.0,
                    run_immediately=False,
                )
            except RuntimeError as exc:
                self._last_error = str(exc)
                self._log("WARNING", "Could not register recurring task", error=exc)

    def _scheduled_tick(self) -> None:
        result = self.run_cycle(trigger="scheduled")
        if result.get("status") in ("failed", "blocked"):
            self._last_error = result.get("message") or result.get("error")

    def pause(self, reason: str = "Paused by operator") -> Dict[str, Any]:
        """Pause all automatic learning and interrupt any in-flight cycle."""
        with self._lock:
            self.storage.set_state("paused", "1")
            self.storage.set_state("pause_reason", reason)
            self._interrupt.set()
            self._cancel_task()
        self._emit("auto_learn.paused", {"reason": reason})
        self._log("INFO", "Auto Learn paused", reason=reason)
        return {"ok": True, "paused": True, "scheduled": False, "reason": reason}

    def resume(self) -> Dict[str, Any]:
        """Resume scheduling and clear the interruption flag."""
        with self._lock:
            self.storage.set_state("paused", "0")
            self.storage.set_state("pause_reason", "")
            self._interrupt.clear()
            self.reschedule()
        self._emit("auto_learn.resumed", {})
        self._log("INFO", "Auto Learn resumed", scheduled=self._task_id is not None)
        return {"ok": True, "paused": False, "scheduled": self._task_id is not None}

    def update_config(
        self,
        changes: Optional[Dict[str, Any]] = None,
        persist: bool = True,
    ) -> Dict[str, Any]:
        """Validate and apply user-controlled configuration updates."""
        with self._lock:
            raw = {k: v for k, v in {**self.config.__dict__, **(changes or {})}.items() if k != "base_dir"}
            candidate = LearningConfig(**raw)
            candidate.validate()
            self.config = candidate
            if persist:
                save_learning_config(candidate)
            self.reschedule()
            return candidate.to_public_dict()

    def interrupt(self) -> None:
        """Signal an in-flight cycle to stop cooperatively at the next safe boundary."""
        self._interrupt.set()

    # ---------------- Policy & Budget Checks ----------------

    def _day(self) -> str:
        return self._clock().strftime("%Y-%m-%d")

    def admission_reason(self, trigger: str = "manual") -> Optional[str]:
        """Return a reason string if a cycle is not permitted, else None."""
        if self.paused:
            return "paused"
        if trigger == "scheduled" and not self.config.scheduling_enabled:
            return "scheduling_disabled"
        now = self._clock()
        inside, reason = is_within_operating_hours(self.config, now)
        if not inside:
            return reason
        usage = self.storage.get_daily_usage(now.strftime("%Y-%m-%d"))
        if usage.runs >= self.config.max_runs_per_day:
            return f"daily_run_limit_reached_{usage.runs}/{self.config.max_runs_per_day}"
        return None

    def _budget_reason(
        self,
        budget: _CycleBudget,
        day: str,
        requests: int = 0,
        bytes_: int = 0,
        documents: int = 0,
        vault_items: int = 0,
    ) -> Optional[str]:
        usage = self.storage.get_daily_usage(day)
        if requests and (
            usage.requests + requests > self.config.max_requests_per_day
            or budget.requests + requests > self.config.max_requests_per_run
        ):
            return "daily_or_run_request_limit_reached"
        if bytes_ and (
            usage.bytes_downloaded + bytes_ > self.config.max_bytes_per_day
            or budget.bytes_downloaded + bytes_ > self.config.max_bytes_per_run
        ):
            return "daily_or_run_byte_limit_reached"
        if documents and usage.documents + documents > self.config.max_docs_per_day:
            return "daily_document_limit_reached"
        if vault_items and usage.vault_items + vault_items > self.config.max_vault_items_per_day:
            return "daily_vault_item_limit_reached"
        return None

    def _consume(
        self,
        budget: _CycleBudget,
        day: str,
        requests: int = 0,
        bytes_: int = 0,
        documents: int = 0,
        vault_items: int = 0,
    ) -> None:
        budget.requests += requests
        budget.bytes_downloaded += bytes_
        budget.documents += documents
        budget.vault_items += vault_items
        if requests or bytes_ or documents or vault_items:
            self.storage.increment_daily(
                day, requests=requests, bytes_downloaded=bytes_,
                documents=documents, vault_items=vault_items,
            )

    # ---------------- Topic Management ----------------

    def add_topic(
        self,
        query: str,
        approved: bool = False,
        approved_by: str = "",
        category: str = "research",
        tags: Optional[List[str]] = None,
        interval_minutes: Optional[int] = None,
        max_results: Optional[int] = None,
        enabled: bool = True,
    ) -> ResearchTopic:
        if not self.config.require_topic_approval and not approved:
            approved = True
            approved_by = approved_by or "auto_learn_config"
        topic = ResearchTopic(
            query=query,
            approved=bool(approved),
            approved_by=approved_by.strip(),
            approved_at=utc_now_iso() if approved else None,
            category=category or "research",
            tags=list(tags or []),
            interval_minutes=interval_minutes if interval_minutes is not None else 120,
            max_results=max_results if max_results is not None else min(5, self.config.max_results_per_topic),
            enabled=bool(enabled),
        )
        topic.validate()
        existing = self.storage.get_topic_by_query(topic.query)
        if existing is not None:
            raise ValueError(f"Research topic '{topic.query}' already exists (#{existing.topic_id}).")
        created = self.storage.add_topic(topic)
        self._emit("auto_learn.topic_added", created.to_dict())
        return created

    def approve_topic(self, topic_id: int, approved_by: str) -> Optional[ResearchTopic]:
        if not str(approved_by or "").strip():
            raise ValueError("Explicit approved_by user is required to approve a research topic.")
        topic = self.storage.update_topic(
            topic_id,
            {
                "approved": True,
                "approved_by": approved_by.strip(),
                "approved_at": utc_now_iso(),
            },
        )
        if topic is not None:
            self._emit("auto_learn.topic_approved", topic.to_dict())
        return topic

    def update_topic(self, topic_id: int, changes: Dict[str, Any]) -> Optional[ResearchTopic]:
        if "query" in changes:
            q = str(changes["query"]).strip()
            if len(q) < 2 or len(q) > 240:
                raise ValueError("Research topic query must be 2..240 characters.")
            other = self.storage.get_topic_by_query(q)
            if other is not None and other.topic_id != topic_id:
                raise ValueError(f"Research topic '{q}' already exists (#{other.topic_id}).")
        if changes.get("approved") and not str(changes.get("approved_by") or "").strip():
            current = self.storage.get_topic(topic_id)
            if current is None or not current.approved_by:
                raise ValueError("Explicit approved_by user is required to approve a research topic.")
        return self.storage.update_topic(topic_id, changes)

    def list_topics(self) -> List[Dict[str, Any]]:
        return [t.to_dict() for t in self.storage.list_topics()]

    def delete_topic(self, topic_id: int) -> bool:
        return self.storage.delete_topic(topic_id)

    def _due_topics(self, max_topics: int) -> List[ResearchTopic]:
        now = self._clock()
        approved = self.storage.list_topics(approved_only=True, enabled_only=True)
        due: List[ResearchTopic] = []
        for topic in approved:
            if topic.last_run_at:
                try:
                    last = datetime.fromisoformat(topic.last_run_at)
                    elapsed_min = (now - last).total_seconds() / 60.0
                    if elapsed_min < topic.interval_minutes:
                        continue
                except ValueError:
                    pass
            due.append(topic)
        due.sort(key=lambda t: (t.last_run_at or "", t.topic_id or 0))
        return due[:max_topics]

    # ---------------- Learning Cycle ----------------

    def run_cycle(
        self,
        trigger: str = "manual",
        topic_id: Optional[int] = None,
        query: Optional[str] = None,
        approved_by: str = "",
        max_topics: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Run one real learning cycle with topic approval, quality and budget enforcement."""
        if not self._cycle_lock.acquire(blocking=False):
            return {"ok": False, "status": "busy", "message": "Another learning cycle is already running."}
        try:
            return self._run_cycle_locked(
                trigger=trigger, topic_id=topic_id, query=query,
                approved_by=approved_by, max_topics=max_topics,
            )
        finally:
            self._cycle_lock.release()

    def _new_run(self, query: str, trigger: str, topic_id: Optional[int]) -> LearningRun:
        run = self.storage.add_run(
            LearningRun(topic_id=topic_id, query=query[:240], trigger=trigger, started_at=utc_now_iso())
        )
        self.storage.increment_daily(self._day(), runs=1)
        return run

    def _finish_run(self, run: LearningRun, status: str, message: str = "", error: Optional[str] = None) -> Dict[str, Any]:
        finished = self.storage.finish_run(
            run.run_id,
            {
                "finished_at": utc_now_iso(),
                "status": status,
                "message": message[:600],
                "error": error,
                "duration_ms": round((time.perf_counter() - run._started_perf) * 1000.0, 2)
                if hasattr(run, "_started_perf") else 0.0,
            },
        )
        payload = finished.to_dict() if finished is not None else run.to_dict()
        self._emit(
            "auto_learn.run_completed",
            {"run_id": payload["run_id"], "status": status, "processed": payload["processed"],
             "vault_items": payload["vault_items"], "trigger": run.trigger},
        )
        return {"ok": status in ("completed", "skipped"), "status": status, "run": payload}

    def _run_cycle_locked(
        self,
        trigger: str,
        topic_id: Optional[int],
        query: Optional[str],
        approved_by: str,
        max_topics: Optional[int],
    ) -> Dict[str, Any]:
        start_perf = time.perf_counter()
        day = self._day()
        reason = self.admission_reason(trigger)
        label = f"topic #{topic_id}" if topic_id else (f"query '{query[:80]}'" if query else "scheduled topics")
        run = self._new_run(query or label, trigger, topic_id)
        run._started_perf = start_perf  # type: ignore[attr-defined]
        if reason:
            return self._finish_run(run, "blocked", reason)

        if self.hunter is None or self.reader is None:
            return self._finish_run(run, "failed", "Web Hunter / Deep Reader services unavailable.", "required_module_unavailable")

        topics: List[ResearchTopic] = []
        if topic_id is not None:
            t = self.storage.get_topic(topic_id)
            if t is None:
                return self._finish_run(run, "failed", f"Topic #{topic_id} not found.", "topic_not_found")
            if not t.approved and self.config.require_topic_approval and not approved_by:
                return self._finish_run(run, "blocked", "Topic is not user-approved; approve it first.")
            if not t.enabled:
                return self._finish_run(run, "blocked", "Topic is disabled.")
            topics = [t]
        elif query:
            t = self.storage.get_topic_by_query(query)
            if t is None:
                t = ResearchTopic(
                    query=query,
                    approved=bool(approved_by) or not self.config.require_topic_approval,
                    approved_by=approved_by.strip(),
                    approved_at=utc_now_iso() if approved_by else None,
                    max_results=min(5, self.config.max_results_per_topic),
                )
                t.validate()
                t = self.storage.add_topic(t)
            elif not t.approved and self.config.require_topic_approval and not approved_by:
                return self._finish_run(run, "blocked", "Topic is not user-approved; approve it first.")
            topics = [t]
        else:
            limit = max_topics if max_topics is not None else self.config.max_topics_per_cycle
            topics = self._due_topics(max(1, min(int(limit), 10)))

        if not topics:
            return self._finish_run(run, "skipped", "No due approved research topics.")

        for topic in topics:
            if not topic.approved and not approved_by:
                return self._finish_run(run, "blocked", "Topic is not user-approved; approve it first.")
            if not topic.enabled:
                return self._finish_run(run, "blocked", f"Topic '{topic.query}' is disabled.")

        budget = _CycleBudget()
        total = {
            "discovered": 0, "accepted": 0, "duplicates": 0, "blocked": 0,
            "quality_rejected": 0, "processed": 0, "vault_items": 0,
            "bytes_downloaded": 0, "requests_made": 0,
        }
        statuses: List[str] = []
        messages: List[str] = []

        for topic in topics:
            if self._interrupt.is_set():
                statuses.append("interrupted")
                messages.append("Interrupted before topic start (paused/stopped).")
                break
            res = self._run_topic(topic, run, budget, day, approved_by)
            statuses.append(res["status"])
            if res.get("message"):
                messages.append(f"[{topic.query}] {res['message']}")
            for k in total:
                total[k] += res.get(k, 0)
            if res["status"] == "interrupted":
                break

        updates = dict(total)
        updates["finished_at"] = utc_now_iso()
        updates["duration_ms"] = round((time.perf_counter() - start_perf) * 1000.0, 2)
        if "interrupted" in statuses:
            status = "interrupted"
        elif "limited" in statuses and not total["processed"]:
            status = "limited"
        elif "failed" in statuses and not total["processed"]:
            status = "failed"
        elif total["processed"]:
            status = "completed"
        else:
            status = "completed" if all(s == "completed" for s in statuses) else "limited"
        msg = " · ".join(messages)[:600] or (
            f"Processed {total['processed']} public document(s), "
            f"{total['vault_items']} Knowledge Vault item(s), "
            f"{total['duplicates']} duplicate(s), {total['blocked']} restriction(s)."
        )
        result = self._finish_run(run, status, msg)
        result["totals"] = total
        return result

    def _run_topic(
        self,
        topic: ResearchTopic,
        run: LearningRun,
        budget: _CycleBudget,
        day: str,
        approved_by: str,
    ) -> Dict[str, Any]:
        totals = {
            "discovered": 0, "accepted": 0, "duplicates": 0, "blocked": 0,
            "quality_rejected": 0, "processed": 0, "vault_items": 0,
            "bytes_downloaded": 0, "requests_made": 0,
        }
        provider_name = self.hunter.config.active_provider
        provider = self.hunter.providers.get(provider_name)
        if provider is None or not provider.is_configured():
            return {"status": "failed", "message": f"Discovery provider '{provider_name}' is not configured.", **totals}

        limit = min(topic.max_results, self.config.max_results_per_topic)
        reason = self._budget_reason(budget, day, requests=1)
        if reason:
            return {"status": "limited", "message": reason, **totals}

        self._consume(budget, day, requests=1)
        totals["requests_made"] += 1
        try:
            results = provider.search(topic.query, limit, self.hunter.http_client)
        except Exception as exc:
            self._log("ERROR", "Public discovery failed", error=exc, query=topic.query)
            return {"status": "failed", "message": f"{type(exc).__name__}: {exc}", **totals}

        for item in results:
            if self._interrupt.is_set():
                return {"status": "interrupted", "message": "Interrupted by operator pause/stop.", **totals}
            totals["discovered"] += 1
            check = validate_url(item.url)
            if not check.valid:
                totals["blocked"] += 1
                continue
            canonical = check.canonical_url
            domain = check.domain

            quality = evaluate_source(
                url=canonical,
                title=item.title,
                snippet=item.snippet,
                domain=domain,
                provider=provider_name,
                publication_date=item.publication_date,
                trusted_domains=self.config.trusted_domains,
                domain_filter=self.hunter.domain_filter,
                min_quality_score=self.config.min_quality_score,
            )
            if not quality.accepted:
                totals["blocked"] += 1
                continue

            if self.storage.has_url(canonical) or self.hunter.storage.has_url(canonical):
                totals["duplicates"] += 1
                continue

            robots_delay: Optional[float] = None
            if getattr(self.hunter.config, "respect_robots_txt", True):
                reason = self._budget_reason(budget, day, requests=1)
                if reason:
                    return {"status": "limited", "message": reason, **totals}
                self._consume(budget, day, requests=1)
                totals["requests_made"] += 1
                robots_res = self.hunter.robots.check(canonical)
                robots_delay = robots_res.crawl_delay_s
                if not robots_res.allowed:
                    totals["blocked"] += 1
                    self._log("INFO", "Respected robots.txt", url=canonical, reason=robots_res.reason)
                    continue

            reason = self._budget_reason(budget, day, requests=1)
            if reason:
                return {"status": "limited", "message": reason, **totals}
            self._consume(budget, day, requests=1)
            totals["requests_made"] += 1
            fetch = self.hunter.http_client.fetch(canonical, crawl_delay_s=robots_delay)
            self._consume(budget, day, bytes_=fetch.bytes_read)
            totals["bytes_downloaded"] += fetch.bytes_read
            if (budget.bytes_downloaded > self.config.max_bytes_per_run
                    or self.storage.get_daily_usage(day).bytes_downloaded > self.config.max_bytes_per_day):
                return {"status": "limited", "message": "daily_or_run_byte_limit_reached", **totals}

            if fetch.access_restricted or not fetch.ok:
                totals["blocked"] += 1
                self._log("INFO", "Respected website access restriction", url=canonical, error=fetch.error)
                continue

            final_quality = evaluate_source(
                url=canonical,
                title=item.title or domain,
                snippet=item.snippet,
                domain=domain,
                provider=provider_name,
                publication_date=item.publication_date,
                http_status=fetch.status,
                content_type=fetch.content_type,
                body_text=fetch.body_text,
                notes=item.snippet,
                trusted_domains=self.config.trusted_domains,
                domain_filter=self.hunter.domain_filter,
                min_quality_score=self.config.min_quality_score,
            )
            if not final_quality.accepted:
                totals["quality_rejected"] += 1
                continue

            content_hash = compute_content_hash(fetch.body_text)
            if (self.storage.has_hash(content_hash)
                    or self.reader.vault.find_by_hash(content_hash) is not None):
                totals["duplicates"] += 1
                continue

            reason = self._budget_reason(budget, day, documents=1)
            if reason:
                return {"status": "limited", "message": reason, **totals}

            filename = self._filename_for(canonical, fetch.content_type)
            payload = fetch.body_text.encode("utf-8")
            if len(payload) > self.reader.config.max_file_bytes:
                totals["quality_rejected"] += 1
                continue
            analyzed = self.reader.analyze_bytes(
                filename=filename, data=payload, source_url=canonical
            )
            if analyzed.get("status") == "duplicate":
                totals["duplicates"] += 1
                continue
            if not analyzed.get("ok") or analyzed.get("status") != "completed":
                totals["quality_rejected"] += 1
                continue

            doc = analyzed.get("document") or {}
            vault_items = 0
            if self.vault is not None:
                available = self.config.max_vault_items_per_day - self.storage.get_daily_usage(day).vault_items
                if available > 0:
                    ingested = self.vault.ingest_reader_document(doc, actor="auto_learn")
                    vault_items = min(int(ingested.get("created_count", 0)), available)

            self._consume(budget, day, documents=1, vault_items=vault_items)
            totals["processed"] += 1
            totals["accepted"] += 1
            totals["vault_items"] += vault_items

            self.storage.add_item(
                LearnedItem(
                    run_id=run.run_id,
                    url=item.url,
                    canonical_url=canonical,
                    domain=domain,
                    title=str(doc.get("title") or item.title or domain)[:300],
                    quality_score=final_quality.score,
                    quality_grade=final_quality.grade,
                    verification_status="unverified",
                    content_hash=content_hash,
                    doc_id=doc.get("doc_id"),
                    vault_items_created=vault_items,
                    summary=str(doc.get("summary") or "")[:600],
                )
            )
            self._emit(
                "auto_learn.item_learned",
                {
                    "run_id": run.run_id, "url": canonical, "domain": domain,
                    "quality_score": final_quality.score, "doc_id": doc.get("doc_id"),
                    "vault_items": vault_items,
                },
            )

        if topic.topic_id is not None:
            self.storage.update_topic(
                topic.topic_id, {"last_run_at": utc_now_iso(), "run_count": topic.run_count + 1}
            )
        return {"status": "completed", **totals}

    @staticmethod
    def _filename_for(url: str, content_type: str) -> str:
        path = urlsplit(url).path.rstrip("/")
        name = path.rsplit("/", 1)[-1] if path else ""
        suffix = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
        if suffix not in _SUPPORTED_EXTS:
            suffix = _EXT_BY_CONTENT_TYPE.get((content_type or "").split(";")[0].strip().lower(), ".html")
            name = "page" + suffix
        return sanitize_filename(name)

    # ---------------- Inspection ----------------

    def status(self) -> Dict[str, Any]:
        usage = self.storage.get_daily_usage(self._day())
        now = self._clock()
        inside, hours_reason = is_within_operating_hours(self.config, now)
        admission = self.admission_reason("scheduled")
        return {
            "ok": True,
            "phase": "07",
            "model_retraining": False,
            "scheduling_enabled": self.config.scheduling_enabled,
            "scheduled": self._task_id is not None,
            "paused": self.paused,
            "in_operating_hours": inside,
            "operating_hours_reason": hours_reason,
            "admission_reason": admission,
            "recovered_runs": self._recovered_runs,
            "last_error": self._last_error,
            "config": self.config.to_public_dict(),
            "limits": {
                "max_runs_per_day": self.config.max_runs_per_day,
                "max_docs_per_day": self.config.max_docs_per_day,
                "max_requests_per_day": self.config.max_requests_per_day,
                "max_bytes_per_day": self.config.max_bytes_per_day,
                "max_vault_items_per_day": self.config.max_vault_items_per_day,
                "max_requests_per_run": self.config.max_requests_per_run,
                "max_bytes_per_run": self.config.max_bytes_per_run,
            },
            "today_usage": usage.to_dict(),
            "stats": self.storage.stats(self._day()),
            "dependencies": {
                "web_hunter": self.hunter is not None,
                "deep_reader": self.reader is not None,
                "knowledge_vault": self.vault is not None,
                "core_scheduler": self.scheduler is not None,
            },
        }

    def history(self, limit: int = 50) -> Dict[str, Any]:
        return {
            "runs": [r.to_dict() for r in self.storage.list_runs(limit=limit)],
            "items": [i.to_dict() for i in self.storage.list_items(limit=limit)],
            "daily_usage": [d.to_dict() for d in self.storage.list_daily_usage()],
        }
