from __future__ import annotations

from typing import Generic, Literal, TypeVar

from pydantic import BaseModel

from ..core.errors import NotFound

Framework = Literal["AIRAH", "G36"]
FrameworkSlug = Literal["airah", "ashrae-g36"]
SLUG_TO_FRAMEWORK: dict[str, str] = {"airah": "AIRAH", "ashrae-g36": "G36", "AIRAH": "AIRAH", "G36": "G36", "g36": "G36"}
FRAMEWORK_TO_SLUG = {"AIRAH": "airah", "G36": "ashrae-g36"}
FRAMEWORK_LABEL = {"AIRAH": "AIRAH DA28", "G36": "ASHRAE Guideline 36-2021"}


def framework(value: str) -> str:
    fw = SLUG_TO_FRAMEWORK.get(value)
    if fw is None:
        raise NotFound(f"Unknown framework: {value}")
    return fw


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class Chip(BaseModel):
    text: str
    tone: str


class Message(BaseModel):
    detail: str
