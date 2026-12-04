"""Who is acting. This release is single-tenant without login: every request acts as the local user.

Endpoints take `actor: Actor = Depends(current_actor)` and audit logs record `actor.id`, so adding authentication later
means replacing current_actor (and adding per-building permission checks in `require_building_access`) without touching
the endpoints.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import HTTPException


@dataclass(frozen=True)
class Actor:
    id: str
    name: str
    anonymous: bool = True


LOCAL_ACTOR = Actor(id="local", name="Local user")


def current_actor() -> Actor:
    return LOCAL_ACTOR


def require_building_access(actor: Actor, building_id: uuid.UUID) -> None:
    """Project/building-level access check. Single-tenant: the local user may access every building."""
    if actor is None:  # pragma: no cover - placeholder for multi-user permissions
        raise HTTPException(404, "Building not found")
