from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import ElectricityBill, GasBill, WaterBill

MODELS: dict[str, Any] = {"electricity": ElectricityBill, "gas": GasBill, "water": WaterBill}


class BillRepository:
    def __init__(self, db: Session):
        self.db = db

    def list(self, building_id: uuid.UUID, utility: str) -> Sequence[Any]:
        m = MODELS[utility]
        return self.db.scalars(select(m).where(m.building_id == building_id).order_by(m.period)).all()

    def replace(self, building_id: uuid.UUID, utility: str, rows: Sequence[dict[str, Any]]) -> None:
        m = MODELS[utility]
        self.db.execute(delete(m).where(m.building_id == building_id))
        self.db.add_all([m(building_id=building_id, **r) for r in rows])
        self.db.flush()
