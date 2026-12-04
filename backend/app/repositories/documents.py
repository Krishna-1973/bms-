from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import delete

from ..models import BuildingDocument, EquipmentItem, ExtractedDocumentData
from .base import BuildingScoped


class DocumentRepository(BuildingScoped[BuildingDocument]):
    model = BuildingDocument
    label = "Document"

    def by_sha256(self, building_id: uuid.UUID, sha256: str) -> BuildingDocument | None:
        return self.db.scalar(self.query(building_id).where(BuildingDocument.sha256 == sha256))


class ExtractedDataRepository(BuildingScoped[ExtractedDocumentData]):
    model = ExtractedDocumentData
    label = "Extracted value"

    def replace_for_source(self, building_id: uuid.UUID, rows: list[ExtractedDocumentData]) -> None:
        """A new manual supersedes the facts read from the previous one (confirmed / rejected history included). Facts the
        local model read from other documents (method ai:*) belong to those documents and are kept."""
        self.db.execute(delete(ExtractedDocumentData).where(ExtractedDocumentData.building_id == building_id,
                                                            ExtractedDocumentData.method.not_like("ai:%")))
        self.db.add_all(rows)
        self.db.flush()

    def for_building(self, building_id: uuid.UUID) -> Sequence[ExtractedDocumentData]:
        return self.list(building_id, order_by=(ExtractedDocumentData.category, ExtractedDocumentData.field))


class EquipmentRepository(BuildingScoped[EquipmentItem]):
    model = EquipmentItem
    label = "Equipment"

    def clear_from_manual(self, building_id: uuid.UUID) -> None:
        self.db.execute(delete(EquipmentItem).where(EquipmentItem.building_id == building_id,
                                                    EquipmentItem.source == "manual"))
        self.db.flush()
