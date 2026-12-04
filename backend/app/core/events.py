"""In-process thread-safe real-time event bus for Server-Sent Events (SSE).

Background worker threads (indexing, analysis, AI enrichment, report rendering) publish progress events here; async SSE
endpoints subscribe with per-client asyncio queues and stream updates to the browser immediately without polling.
"""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass
from typing import Any


@dataclass
class _Sub:
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[dict[str, Any]]
    building_id: str | None


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: dict[int, _Sub] = {}
        self._next_id = 0
        self._active_jobs: dict[str, dict[str, Any]] = {}

    def subscribe(self, loop: asyncio.AbstractEventLoop, building_id: str | None = None) -> tuple[int, asyncio.Queue[dict[str, Any]]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        with self._lock:
            self._next_id += 1
            sid = self._next_id
            self._subs[sid] = _Sub(loop=loop, queue=q, building_id=building_id)
        return sid, q

    def unsubscribe(self, sid: int) -> None:
        with self._lock:
            self._subs.pop(sid, None)

    def set_job(self, job_id: str, info: dict[str, Any] | None) -> None:
        with self._lock:
            if info is None:
                self._active_jobs.pop(job_id, None)
            else:
                self._active_jobs[job_id] = {**info, "updated_at": time.time()}
            snapshot = list(self._active_jobs.values())
        self.publish("system.jobs", {"active": len(snapshot), "jobs": snapshot})

    def active_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._active_jobs.values())

    def publish(self, event_type: str, payload: dict[str, Any], *, building_id: str | None = None) -> None:
        event = {
            "type": event_type,
            "building_id": building_id,
            "data": payload,
            "ts": int(time.time() * 1000),
        }
        with self._lock:
            subs = list(self._subs.values())
        for sub in subs:
            if sub.building_id and building_id and sub.building_id != building_id:
                continue
            try:
                sub.loop.call_soon_threadsafe(_put_nowait, sub.queue, event)
            except RuntimeError:
                pass


def _put_nowait(q: asyncio.Queue[dict[str, Any]], item: dict[str, Any]) -> None:
    try:
        q.put_nowait(item)
    except asyncio.QueueFull:
        try:
            q.get_nowait()
            q.put_nowait(item)
        except (asyncio.QueueEmpty, asyncio.QueueFull):
            pass


bus = EventBus()


def emit(event_type: str, payload: dict[str, Any], *, building_id: Any = None) -> None:
    bid = str(building_id) if building_id is not None else None
    bus.publish(event_type, payload, building_id=bid)
