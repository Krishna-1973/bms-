"""A4 PDF from report HTML with headless Chromium (Playwright): selectable text, embedded fonts, repeated table headers,
named landscape pages, and a running header and footer with "Page X of Y".

The page is loaded from a private origin that only serves the report and the files under reports/static (fonts,
logos); every other request is refused, so a report never reaches the network. Playwright's sync API cannot run in a
thread that has an asyncio loop, so each render runs on a worker thread of its own."""
from __future__ import annotations

import logging
import mimetypes
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from functools import lru_cache
from html import escape
from pathlib import Path

log = logging.getLogger("bvd.reports.pdf")
ORIGIN = "https://report.bvd.invalid/"
MARGIN = {"top": "17mm", "bottom": "15mm", "left": "12mm", "right": "12mm"}
# long-lived idle workers; not "bvd-" named, which marks background tasks that finish (tests wait for those)
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="chromium-pdf")
_PAGE = re.compile(rb"/Type\s*/Page(?![A-Za-z])")


class ChromiumUnavailable(RuntimeError):
    """Playwright or its Chromium build is not installed, or the browser could not render."""


def page_count(pdf: bytes) -> int:
    return len(_PAGE.findall(pdf))


def _probe() -> bool:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        return Path(p.chromium.executable_path).exists()


@lru_cache(maxsize=1)
def available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False
    try:
        return _POOL.submit(_probe).result(timeout=30)
    except Exception as e:  # noqa: BLE001 - any failure means the engine is not usable here
        log.info("chromium unavailable", extra={"error": str(e)[:200]})
        return False


def header_footer(building: str, title: str, framework: str, version: str | None) -> tuple[str, str]:
    """Header: building, report kind and framework. Footer: confidentiality, report version and "Page X of Y".
    Chromium renders these outside the page content, so they carry their own font and size."""
    box = ("width:100%;margin:0 12mm;display:flex;justify-content:space-between;align-items:center;"
           "font-family:Inter,'Segoe UI',Arial,sans-serif;font-size:7.5pt;color:#5B5F75;"
           "-webkit-print-color-adjust:exact;print-color-adjust:exact")
    head = (f'<div style="{box};padding-bottom:2mm;border-bottom:.4pt solid #DCDFE8">'
            f'<span style="font-weight:600;color:#1D1B53">{escape(building)}</span>'
            f'<span>{escape(title)} · {escape(framework)}</span></div>')
    ver = f" · Version {escape(version)}" if version else ""
    foot = (f'<div style="{box}"><span>Confidential{ver}</span>'
            '<span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span></div>')
    return head, foot


def _static_file(static: Path, url: str) -> Path | None:
    rel = url[len(ORIGIN):].split("?", 1)[0].split("#", 1)[0]
    p = (static / rel).resolve()
    return p if p.is_file() and static.resolve() in p.parents else None


def _router(html: str, static: Path):  # noqa: ANN202
    def route(r) -> None:  # noqa: ANN001 - playwright Route
        url = r.request.url
        if url == ORIGIN:
            r.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
            return
        f = _static_file(static, url) if url.startswith(ORIGIN) else None
        if f is None:
            r.abort()
            return
        r.fulfill(status=200, content_type=mimetypes.guess_type(f.name)[0] or "application/octet-stream",
                  body=f.read_bytes())
    return route


def _render(html: str, static: Path, header: str, footer: str, scale: float, timeout_ms: float) -> bytes:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(timeout_ms)
            page.route("**/*", _router(html, static))
            page.goto(ORIGIN, wait_until="load")
            page.evaluate("document.fonts.ready.then(() => true)")
            return page.pdf(format="A4", print_background=True, prefer_css_page_size=True,
                            display_header_footer=True, header_template=header, footer_template=footer,
                            margin=MARGIN, scale=scale, tagged=True, outline=True)
        finally:
            browser.close()


def render(html: str, *, static: Path, header: str, footer: str, scale: float = 1.0, timeout_s: float = 90) -> bytes:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError as e:
        raise ChromiumUnavailable("Playwright is not installed") from e
    fut = _POOL.submit(_render, html, static, header, footer, scale, timeout_s * 1000)
    try:
        return fut.result(timeout=timeout_s + 30)
    except FutureTimeout as e:
        raise ChromiumUnavailable(f"Chromium did not finish within {timeout_s:.0f} s") from e
    except Exception as e:  # noqa: BLE001 - browser missing or crashed; the caller falls back
        raise ChromiumUnavailable(f"{type(e).__name__}: {e}"[:400]) from e
