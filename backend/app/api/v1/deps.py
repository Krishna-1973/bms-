from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Path, UploadFile
from sqlalchemy.orm import Session

from ...core.config import get_settings
from ...core.database import get_db
from ...core.errors import PayloadTooLarge
from ...core.security import Actor, current_actor, require_building_access
from ...models import Building
from ...repositories import BuildingRepository

DB = Annotated[Session, Depends(get_db)]
ActorDep = Annotated[Actor, Depends(current_actor)]


def get_building(building_id: Annotated[uuid.UUID, Path(description="Building id")], db: DB, actor: ActorDep) -> Building:
    b = BuildingRepository(db).get(building_id)
    require_building_access(actor, b.id)
    return b


BuildingDep = Annotated[Building, Depends(get_building)]


async def read_upload(f: UploadFile) -> tuple[str, bytes]:
    """Read an uploaded file, refusing it as soon as it passes the size limit."""
    limit = get_settings().max_upload_bytes
    chunks, size = [], 0
    while True:
        chunk = await f.read(1024 * 1024)
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise PayloadTooLarge(f"{f.filename or 'File'} is larger than the {limit // (1024 * 1024)} MB limit.")
        chunks.append(chunk)
    return f.filename or "upload", b"".join(chunks)
