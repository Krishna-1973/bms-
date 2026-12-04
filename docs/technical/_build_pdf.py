"""Build BuildingValueDiscovery-Technical-Document-1.8.1.pdf from index.html."""
from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
HTML = ROOT / "index.html"
OUT = ROOT / "BuildingValueDiscovery-Technical-Document-1.8.1.pdf"

HEADER = """
<div style="width:100%;margin:0 14mm;display:flex;justify-content:space-between;align-items:center;
font-family:'Segoe UI',Arial,sans-serif;font-size:8pt;color:#5b6578;padding-bottom:2mm;
border-bottom:0.4pt solid #dde3ee;-webkit-print-color-adjust:exact;print-color-adjust:exact">
  <span style="font-weight:600;color:#1a2332">Building Value Discovery</span>
  <span>Technical Document · Version 1.8.1</span>
</div>
"""

FOOTER = """
<div style="width:100%;margin:0 14mm;display:flex;justify-content:space-between;align-items:center;
font-family:'Segoe UI',Arial,sans-serif;font-size:8pt;color:#5b6578;
-webkit-print-color-adjust:exact;print-color-adjust:exact">
  <span>Confidential</span>
  <span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span>
</div>
"""


def main() -> None:
    url = HTML.as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(url, wait_until="networkidle")
        page.emulate_media(media="print")
        page.pdf(
            path=str(OUT),
            format="A4",
            print_background=True,
            display_header_footer=True,
            header_template=HEADER,
            footer_template=FOOTER,
            margin={"top": "16mm", "bottom": "14mm", "left": "12mm", "right": "12mm"},
        )
        browser.close()

    print(f"Wrote {OUT} ({OUT.stat().st_size:,} bytes)")

    try:
        import fitz  # PyMuPDF
    except ImportError:
        from pypdf import PdfReader

        reader = PdfReader(str(OUT))
        print(f"Pages: {len(reader.pages)}")
        text0 = reader.pages[0].extract_text() or ""
    else:
        doc = fitz.open(str(OUT))
        print(f"Pages: {doc.page_count}")
        text0 = doc[0].get_text() or ""
        doc.close()
    print("--- page 1 preview ---")
    print(text0[:700])


if __name__ == "__main__":
    main()
