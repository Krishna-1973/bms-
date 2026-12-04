"""CSV / TXT documents. The bill parsers read the text as the original did; pandas is used to read tabular point lists
and to report what a table contains before it is applied."""
from __future__ import annotations

import io
import re

from ..document_processing.pdf_text import DocumentError, decode_text


def text(data: bytes) -> str:
    return decode_text(data)


def _delimiter(sample: str) -> str:
    first = next((ln for ln in sample.splitlines() if ln.strip()), "")
    counts = {d: first.count(d) for d in (",", "\t", ";", "|")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] else ","


def table(data: bytes | str) -> list[dict[str, str]]:
    """Rows of a delimited table as {header: value}, headers lower-cased and trimmed, blank rows dropped."""
    import pandas as pd
    raw = data if isinstance(data, str) else decode_text(data)
    if not raw.strip():
        return []
    try:
        df = pd.read_csv(io.StringIO(raw), sep=_delimiter(raw), dtype=str, keep_default_na=False, skip_blank_lines=True,
                         on_bad_lines="skip", engine="python")
    except Exception as e:  # noqa: BLE001 - pandas raises several parser error types
        raise DocumentError(f"Could not read the table: {e}") from e
    df.columns = [re.sub(r"\s+", " ", str(c)).strip().lower() for c in df.columns]
    rows = df.to_dict(orient="records")
    return [{k: str(v).strip() for k, v in r.items()} for r in rows if any(str(v).strip() for v in r.values())]
