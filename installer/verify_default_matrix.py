"""Fail install when the shipped AIRAH default has no Site object references.

Other laptops showed overall ~25 / Sensor 0 when an empty AIRAH "specs"
template was used as the matrix. Setup must refuse that.
"""
from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: verify_default_matrix.py <backend_dir> <matrix_xlsx>", flush=True)
        return 2
    backend = Path(sys.argv[1])
    matrix = Path(sys.argv[2])
    sys.path.insert(0, str(backend))
    from app.document_processing.matrix import is_airah_matrix_workbook, read_matrix
    from app.engines.airah import load_wb, site_status_from_wb

    if not matrix.is_file():
        print(f"FAIL: matrix missing: {matrix}", flush=True)
        return 1
    data = matrix.read_bytes()
    if not is_airah_matrix_workbook(data, matrix.name):
        print(f"FAIL: not an AIRAH matrix: {matrix}", flush=True)
        return 1
    st = site_status_from_wb(load_wb(read_matrix(data, matrix.name)))
    n = sum(1 for v in st.values() if v["s"] > 0)
    if n < 10:
        print(f"FAIL: empty matrix (site refs={n}): {matrix}", flush=True)
        return 1
    print(f"OK: {n} site-mapped points in {matrix.name}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
