"""Bundled AIRAH + ASHRAE G36 matrices used when the user does not upload their own.

Copies ship under samples/defaults (installer). An in-package fallback under
backend/app/data/defaults exists so import still works if samples/ is missing.

Never depend on a developer Desktop path — other laptops will not have it.
Never ship/select an empty AIRAH "specs" template (0 site refs → overall ~25).
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

# Always-available copy next to this module (survives odd install layouts).
PACKAGE_DEFAULTS = Path(__file__).resolve().parent.parent / "data" / "defaults"

# Refuse any default workbook that would produce Sensor 0 / overall ~25.
_MIN_SITE_REFS = 10


def samples_dir() -> Path | None:
    env = os.environ.get("BVD_SAMPLES_DIR")
    if env:
        p = Path(env)
        if p.is_dir():
            return p
    here = Path(__file__).resolve()
    candidates: list[Path] = []
    # install/repo root = parents[3] from backend/app/services/
    candidates.append(here.parents[3] / "samples")
    candidates.append(here.parents[4] / "samples")
    try:
        from ..core.config import get_settings
        fd = get_settings().frontend_dir
        if fd:
            candidates.insert(0, Path(fd).resolve().parent / "samples")
            candidates.insert(0, Path(fd).resolve().parent.parent / "samples")
    except Exception:  # noqa: BLE001
        pass
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def _site_ref_count(path: Path) -> int:
    """How many AIRAH points have a Site object reference in this workbook."""
    try:
        from ..document_processing.matrix import is_airah_matrix_workbook, read_matrix
        from ..engines.airah import load_wb, site_status_from_wb
        data = path.read_bytes()
        if not is_airah_matrix_workbook(data, path.name):
            return -1
        st = site_status_from_wb(load_wb(read_matrix(data, path.name)))
        return sum(1 for v in st.values() if v["s"] > 0)
    except Exception:  # noqa: BLE001
        return -1


def _is_filled_airah(path: Path | None) -> bool:
    return bool(path and path.is_file() and path.stat().st_size > 1000 and _site_ref_count(path) >= _MIN_SITE_REFS)


def _ensure_package_defaults() -> Path:
    """Copy filled matrices into backend/app/data/defaults if missing or empty."""
    PACKAGE_DEFAULTS.mkdir(parents=True, exist_ok=True)
    samples = samples_dir()
    wanted = {
        "AIRAH_Site_Points_Matrix.xlsx": [
            (samples / "defaults" / "AIRAH_Site_Points_Matrix.xlsx") if samples else None,
            (samples / "BMS_Points.xlsx") if samples else None,
        ],
        "G36_Traceability_Matrix_Point_Mapping.xlsx": [
            (samples / "defaults" / "G36_Traceability_Matrix_Point_Mapping.xlsx") if samples else None,
        ],
    }
    for name, sources in wanted.items():
        dest = PACKAGE_DEFAULTS / name
        if name.startswith("AIRAH") and _is_filled_airah(dest):
            continue
        if not name.startswith("AIRAH") and dest.is_file() and dest.stat().st_size > 1000:
            continue
        for src in sources:
            if not src or not src.is_file():
                continue
            if name.startswith("AIRAH") and not _is_filled_airah(src):
                continue
            shutil.copy2(src, dest)
            break
    return PACKAGE_DEFAULTS


def default_matrix_files() -> list[tuple[str, Path, str]]:
    """Return [(framework_hint, path, upload_filename), ...] to import in order."""
    samples = samples_dir()
    pkg = _ensure_package_defaults()
    out: list[tuple[str, Path, str]] = []

    airah_candidates = [
        pkg / "AIRAH_Site_Points_Matrix.xlsx",
    ]
    if samples:
        airah_candidates += [
            samples / "defaults" / "AIRAH_Site_Points_Matrix.xlsx",
            samples / "BMS_Points.xlsx",
        ]
    for p in airah_candidates:
        if _is_filled_airah(p):
            out.append(("airah", p, "BMS_Points.xlsx"))
            break

    g36_candidates = [
        pkg / "G36_Traceability_Matrix_Point_Mapping.xlsx",
    ]
    if samples:
        g36_candidates.append(samples / "defaults" / "G36_Traceability_Matrix_Point_Mapping.xlsx")
    for p in g36_candidates:
        if p.is_file() and p.stat().st_size > 1000:
            out.append(("ashrae-g36", p, "G36_Traceability_Matrix.xlsx"))
            break

    return out


def import_defaults(db, building, actor) -> dict:
    """Import bundled AIRAH + G36 matrices. Raises if AIRAH site mapping stays empty."""
    from ..core.errors import ValidationFailed
    from ..schemas.common import framework as fw_norm
    from . import document_service, points_service

    files = default_matrix_files()
    airah_files = [f for f in files if f[0] == "airah"]
    if not airah_files:
        raise ValidationFailed(
            "No filled default AIRAH matrix found (need Site object references). "
            "Re-install Building Value Discovery with Setup 1.8.5 or later, "
            "or upload a filled BMS_Points.xlsx under BMS points.")

    imported = []
    messages: list[str] = []
    for fw_hint, path, upload_name in files:
        data = path.read_bytes()
        fws = [fw_norm("airah"), fw_norm("ashrae-g36")] if fw_hint == "airah" else [fw_norm("ashrae-g36")]
        result = document_service.import_point_list(db, building, upload_name, data, fws, actor)
        imported.append({
            "file": path.name,
            "path": str(path),
            "framework": fw_hint,
            "matched": dict(result.matched or {}),
        })
        messages.extend(list(result.messages or []))

    # Prove AIRAH site mapping actually stuck (prevents overall-25 / Sensor 0 reports).
    airah = points_service.mappings_out(db, building, "AIRAH")
    counts = airah.counts
    mapped = int(counts.mapped) + int(counts.verified)
    verified = int(counts.verified)

    if mapped < _MIN_SITE_REFS:
        raise ValidationFailed(
            f"Default AIRAH matrix loaded but only {mapped} points are mapped. "
            "Upload a filled BMS_Points.xlsx (Site object reference column) and try again.")

    messages.append(f"AIRAH mapping ready: {mapped} mapped ({verified} verified).")
    return {"imported": imported, "messages": messages, "mapped": mapped, "verified": verified}
