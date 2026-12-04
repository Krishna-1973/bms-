"""Extract the reference data, sample site and brand assets from legacy/original.html.

Run from the repository root:  python backend/scripts/extract_refdata.py
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "legacy" / "original.html"
DATA = ROOT / "backend" / "app" / "engines" / "data"
REPORT_STATIC = ROOT / "backend" / "app" / "reports" / "static"
FRONT_ASSETS = ROOT / "frontend" / "assets"
FRONT_CSS = ROOT / "frontend" / "css"


def js_const_json(text: str, name: str):
    m = re.search(r"^const " + name + r"=(\{.*\});\s*$", text, re.M)
    if not m:
        raise SystemExit(f"{name} not found")
    return json.loads(m.group(1))


def main() -> None:
    text = SRC.read_text(encoding="utf-8")
    DATA.mkdir(parents=True, exist_ok=True)

    for name, fname in (("DEFAULT_WB", "default_wb.json"), ("G36", "g36.json")):
        data = js_const_json(text, name)
        (DATA / fname).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print("wrote", fname)

    manual = re.search(r"const SAMPLE_MANUAL=`(.*?)`;", text, re.S).group(1)
    unmapped = re.search(r"const SAMPLE_UNMAPPED='([^']*)'", text).group(1).split(" ")
    verified = re.search(r"const SAMPLE_VERIFIED='([^']*)'", text).group(1).split(" ")
    bills = re.search(r"function sampleBills\(\)\{.*?return '([^']*)';", text, re.S).group(1).replace("\\n", "\n")
    sample = {
        "manual": manual,
        "unmapped": unmapped,
        "verified": verified,
        "bills_csv": bills,
        "manual_name": "",
        "site": {
            "name": "Citadines Trafalgar Square, London",
            "currency": "£|en-GB",
            "area": None,
            "hours": None,
            "bench": 131.32,
            "hvac": 59,
            "dem": 0,
            "gas_heat": 80,
            "tower_w": None,
            "wat_rate": None,
            "gas_rate": None,
            "rate": 0.265,
            "nabers_on": True,
            "nabers_type": "75",
            "nabers_ref": 75,
        },
        "banner": "Citadines Trafalgar Square loaded. Bills and building description come from the December 2024 "
                  "energy audit (2023 electricity). The BMS point mapping is still the example status — upload the "
                  "site's filled matrix for a point-accurate result.",
    }
    (DATA / "sample_site.json").write_text(json.dumps(sample, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote sample_site.json")

    brand_line = re.search(r"^const BRAND=\{(.*)\};\s*$", text, re.M).group(1)
    fields = dict(re.findall(r"(\w+):'([^']*)'", brand_line))
    REPORT_STATIC.mkdir(parents=True, exist_ok=True)
    FRONT_ASSETS.mkdir(parents=True, exist_ok=True)
    for key, fname in (("logoW", "logo-white.png"), ("logoD", "logo-dark.png"), ("mark", "mark.png")):
        raw = base64.b64decode(fields[key].split(",", 1)[1])
        for folder in (REPORT_STATIC, FRONT_ASSETS):
            (folder / fname).write_bytes(raw)
        print("wrote", fname, len(raw), "bytes")
    (DATA / "brand.json").write_text(json.dumps({"name": fields["name"], "tag": fields["tag"]}, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    write_css(text)


def write_css(text: str) -> None:
    """Split the app stylesheet: screen styles, print modes, and the base the server-side reports use."""
    css = re.search(r"<style>\n(/\* Layout: control-room console.*?)</style>", text, re.S).group(1)
    print_block = re.search(r"@media print\{\n.*?\n  @page\{size:A4;margin:12mm\}\n\}\n", css, re.S).group(0)
    print_extra = "".join(re.findall(r"^body\.print-exec \.xqa[^\n]*\n", css, re.M))
    pdfcap = "".join(re.findall(r"^\.pdfcap[^\n]*\n", css, re.M))
    screen = css.replace(print_block, "").replace(pdfcap, "")
    for line in re.findall(r"^body\.print-exec \.xqa[^\n]*\n", css, re.M):
        screen = screen.replace(line, "")
    (FRONT_CSS / "main.css").write_text(screen, encoding="utf-8")
    (FRONT_CSS / "print.css").write_text("/* Print modes: body.print-exec prints the executive report, body.print-gap the gap analysis. */\n"
                                         + print_block + print_extra, encoding="utf-8")
    (REPORT_STATIC / "base.css").write_text(screen, encoding="utf-8")
    print("wrote main.css, print.css, base.css")


if __name__ == "__main__":
    main()
