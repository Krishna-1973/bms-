"""Versioned prompt templates (one Markdown file per task). Header lines `name:` and `version:`, then `## system` and
`## user` sections. Placeholders are {name}; literal braces in a template are written {{ }}."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).resolve().parent
TASKS = ("classification", "building_info", "equipment", "bms_points", "airah_gap", "g36_gap", "recommendations",
         "executive_writing", "detailed_writing", "quality_review", "chat")


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    system: str
    user: str

    def render(self, **values: object) -> tuple[str, str]:
        class Safe(dict):
            def __missing__(self, key: str) -> str:
                raise KeyError(f"Prompt {self_name} needs a value for {{{key}}}")
        self_name = self.name
        v = Safe({k: "" if x is None else str(x) for k, x in values.items()})
        return self.system.format_map(v), self.user.format_map(v)


@lru_cache
def get(name: str) -> Prompt:
    if name not in TASKS:
        raise KeyError(f"Unknown prompt: {name}")
    raw = (DIR / f"{name}.md").read_text(encoding="utf-8")
    head, _, body = raw.partition("\n## system\n")
    version = re.search(r"^version:\s*(\S+)", head, re.M)
    system, _, user = body.partition("\n## user\n")
    if not version or not system.strip() or not user.strip():
        raise ValueError(f"Prompt file {name}.md needs version:, ## system and ## user")
    return Prompt(name=name, version=version.group(1), system=system.strip(), user=user.strip())


def versions() -> dict[str, str]:
    return {t: get(t).version for t in TASKS}
