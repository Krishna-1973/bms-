"""Background tasks. Each task opens its own unit of work; the rows it works on were committed by the request that
queued it (tasks are sent only after that commit)."""
from __future__ import annotations

import itertools
import logging
import queue
import threading
import uuid
from typing import Any

from ..core.database import session_scope
from ..core.security import Actor
from .celery_app import celery_app

log = logging.getLogger("bvd.tasks")


def _actor(actor_id: str) -> Actor:
    from ..core.security import LOCAL_ACTOR
    return LOCAL_ACTOR if actor_id == LOCAL_ACTOR.id else Actor(id=actor_id, name=actor_id, anonymous=False)


@celery_app.task(name="bvd.run_analysis")
def run_analysis(run_id: str, actor_id: str = "local") -> str:
    from ..repositories import AnalysisRepository
    from ..services import analysis_service
    with session_scope() as db:
        ar = AnalysisRepository(db).by_id(uuid.UUID(run_id))
        if ar.status not in ("queued", "failed"):
            return ar.status
        return analysis_service.execute(db, ar, _actor(actor_id)).status


@celery_app.task(name="bvd.generate_report")
def generate_report(report_id: str) -> str:
    from ..reports import report_service
    with session_scope() as db:
        return report_service.render_stored(db, uuid.UUID(report_id)).status


@celery_app.task(name="bvd.generate_report_pair")
def generate_report_pair(exec_id: str, gap_id: str) -> str:
    from ..reports import report_service
    with session_scope() as db:
        report_service.render_pair(db, uuid.UUID(exec_id), uuid.UUID(gap_id))
        return "done"


@celery_app.task(name="bvd.process_document")
def process_document(document_id: str, actor_id: str = "local") -> str:
    from ..services import document_service
    with session_scope() as db:
        return document_service.process_queued(db, uuid.UUID(document_id), _actor(actor_id)).status


@celery_app.task(name="bvd.index_document")
def index_document(document_id: str) -> str:
    """Embed a document's chunks quickly (high priority), then queue AI extraction at lower priority so interactive
    report generation is never blocked by slow document extraction."""
    from ..core.config import get_settings
    from ..document_intelligence import pipeline
    with session_scope() as db:
        status = pipeline.embed_document(db, uuid.UUID(document_id))
    if get_settings().celery_eager:
        dispatch_background(extract_document, document_id)
    else:
        extract_document.apply(args=(document_id,))
    return status


@celery_app.task(name="bvd.extract_document")
def extract_document(document_id: str) -> str:
    """Run AI extraction (building info & equipment) on an already-embedded document."""
    try:
        from ..services import ai_extraction
        with session_scope() as db:
            ai_extraction.run_for_document(db, uuid.UUID(document_id))
        return "extracted"
    except Exception:  # noqa: BLE001 - the extraction records its own outcome; this only guards the task
        log.exception("ai extraction failed", extra={"document": document_id})
        return "failed"


@celery_app.task(name="bvd.extract_equipment")
def extract_equipment(document_id: str) -> str:
    """The equipment pass of a document, queued again after it paused for another document."""
    try:
        from ..services import ai_extraction
        with session_scope() as db:
            ai_extraction.resume_equipment(db, uuid.UUID(document_id))
        return "extracted"
    except Exception:  # noqa: BLE001 - the extraction records its own outcome; this only guards the task
        log.exception("ai equipment failed", extra={"document": document_id})
        return "failed"


@celery_app.task(name="bvd.enrich_run")
def enrich_run(run_id: str) -> str:
    from ..services import findings_service
    with session_scope() as db:
        return findings_service.enrich(db, uuid.UUID(run_id))


# Two-lane local worker design for eager (single-machine) mode:
#   1. Report lane (bvd-report-worker): interactive report generation runs immediately and is NEVER blocked behind
#      slow background AI extraction or 20-strategy enrichment loops.
#   2. AI lane (bvd-ai-worker): serialized priority queue for document embedding (prio 0), AI extraction (prio 1),
#      and run enrichment (prio 2) so background AI tasks never saturate local Ollama or SQLite.
_REPORT_TASKS = frozenset({"bvd.generate_report_pair", "bvd.generate_report"})
_AI_PRIORITY: dict[str, int] = {
    "bvd.index_document": 0,       # fast embedding (1-2s)
    "bvd.extract_document": 1,     # background document AI extraction
    "bvd.extract_equipment": 1,    # equipment pass resumed after it gave way to another document
    "bvd.enrich_run": 2,           # long-running multi-strategy AI findings enrichment
}

_report_queue: queue.Queue[tuple[int, Any, tuple[str, ...]]] = queue.Queue()
_ai_queue: queue.PriorityQueue[tuple[int, int, Any, tuple[str, ...]]] = queue.PriorityQueue()
_bg_seq = itertools.count()
_bg_worker_lock = threading.Lock()
_bg_workers_started = False
_active_reports = 0
_active_reports_lock = threading.Lock()


def has_higher_priority_pending(my_priority: int) -> bool:
    """True when an interactive report is running/queued or a higher-priority AI job is waiting."""
    with _active_reports_lock:
        if _active_reports > 0 or not _report_queue.empty():
            return True
    with _ai_queue.mutex:
        return any(item[0] < my_priority for item in _ai_queue.queue)


def ai_job_waiting(max_priority: int) -> bool:
    """True when another AI job of this priority or a more urgent one is queued (a document waiting to be read)."""
    with _ai_queue.mutex:
        return any(item[0] <= max_priority for item in _ai_queue.queue)


def ai_lane_busy_with_extraction() -> bool:
    """True when document extract/embed work is queued or running on the AI lane (Fix 11)."""
    from ..core.events import bus
    if ai_job_waiting(1):
        return True
    for meta in bus.active_jobs():
        if meta.get("lane") != "ai" or meta.get("status") != "running":
            continue
        if str(meta.get("task") or "") in ("bvd.extract_document", "bvd.index_document"):
            return True
    return False


def _report_worker_loop() -> None:
    global _active_reports
    from ..core.events import bus
    while True:
        seq, task, args = _report_queue.get()
        job_id = f"{task.name}:{args[0] if args else seq}"
        with _active_reports_lock:
            _active_reports += 1
        bus.set_job(job_id, {"task": task.name, "lane": "report", "args": list(args), "status": "running"})
        try:
            task.apply(args=args)
        except Exception:  # noqa: BLE001
            log.exception("report task failed", extra={"task": task.name})
        finally:
            with _active_reports_lock:
                _active_reports = max(0, _active_reports - 1)
            bus.set_job(job_id, None)
            _report_queue.task_done()


def _ai_worker_loop() -> None:
    from ..core.events import bus
    while True:
        prio, seq, task, args = _ai_queue.get()
        job_id = f"{task.name}:{args[0] if args else seq}"
        bus.set_job(job_id, {"task": task.name, "lane": "ai", "priority": prio, "args": list(args), "status": "running"})
        try:
            task.apply(args=args)
        except Exception:  # noqa: BLE001
            log.exception("background ai task failed", extra={"task": task.name})
        finally:
            bus.set_job(job_id, None)
            _ai_queue.task_done()


def _ensure_bg_workers() -> None:
    global _bg_workers_started
    with _bg_worker_lock:
        if not _bg_workers_started:
            threading.Thread(target=_report_worker_loop, name="bvd-report-worker", daemon=True).start()
            threading.Thread(target=_ai_worker_loop, name="bvd-ai-worker", daemon=True).start()
            _bg_workers_started = True


def dispatch_background(task, *args: str) -> None:
    """Long work: a Celery worker when a broker is configured; in eager mode routed to the interactive report lane or
    serialized AI priority lane so reports are instant and background AI never saturates Ollama/SQLite."""
    from ..core.config import get_settings
    if not get_settings().celery_eager:
        dispatch(task, *args)
        return
    _ensure_bg_workers()
    seq = next(_bg_seq)
    if task.name in _REPORT_TASKS:
        _report_queue.put((seq, task, args))
    else:
        prio = _AI_PRIORITY.get(task.name, 1)
        _ai_queue.put((prio, seq, task, args))


def dispatch(task, *args: str) -> None:
    """Send a task; in eager mode it runs here. Failures inside the task are recorded on the row by the task itself."""
    try:
        task.delay(*args)
    except Exception:  # noqa: BLE001 - broker down: the row stays queued and is reported by its status
        log.exception("could not queue task", extra={"task": task.name})
