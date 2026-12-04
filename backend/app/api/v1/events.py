"""Server-Sent Events (SSE) stream for real-time analysis, indexing, AI enrichment, and report progress."""
from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from ...ai import registry
from ...core.events import bus

router = APIRouter(prefix="/events", tags=["events"])


def _sse(event_type: str, data: dict) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data, default=str)}\n\n"


@router.get("/stream", summary="Real-time Server-Sent Events stream (system status, analysis, indexing, reports)")
async def event_stream(request: Request, building_id: uuid.UUID | None = Query(None)) -> StreamingResponse:
    loop = asyncio.get_running_loop()
    bid = str(building_id) if building_id else None
    sid, queue = bus.subscribe(loop, building_id=bid)

    async def gen() -> AsyncIterator[str]:
        try:
            st = await loop.run_in_executor(None, lambda: registry.status(refresh=False).as_dict())
            yield _sse("system.status", {
                "ai_enabled": st["enabled"],
                "ai_reachable": st["reachable"],
                "chat_available": st["chat_available"],
                "chat_model": st["chat_model"],
                "using_fallback": st["using_fallback"],
                "embedding_available": st["embedding_available"],
                "reason": st["reason"],
                "active_jobs": bus.active_jobs(),
            })
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield _sse(ev["type"], {"building_id": ev["building_id"], "ts": ev["ts"], **ev["data"]})
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(sid)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
