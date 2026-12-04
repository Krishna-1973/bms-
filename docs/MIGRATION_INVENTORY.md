# Migration inventory

Source: `legacy/original.html` (the single-file app, kept unchanged). Everything in its main `<script>` block, from
line 429 on, is listed below with the place it lives now. Line numbers refer to that file.

Python paths are relative to `backend/app/`. Frontend paths are relative to `frontend/`.

## 1. Datasets and constants

| Original (line) | Now | Notes |
|---|---|---|
| `DEFAULT_WB` (430) | `engines/data/default_wb.json` | AIRAH DA28 traceability matrix: 20 strategies (`S`), 113 points (`P`), links (`L`), write conflicts (`C`). |
| `G36` (710), `G36EQ_RULES` (746), `G36ZONE_A` (760), `G36ZONE_EQ` (765), `G36X` (732) | `engines/data/g36.json`, `engines/patterns.py`, `engines/data/constants.json` | ASHRAE G36-2021 point list, clause trace, equipment rules, OEH-to-G36 sequence map. |
| `AIRAH2G36` (731) | `constants.json` → `reference.AIRAH2G36` | Maps AIRAH tags to G36 point IDs. |
| `LAYERS` (431), `LAY` (437), `DOMAINS` (438), `SUBMAP` (439), `ROLEW` (440), `REQ_CTRL` (441), `REQ_MGMT` (442), `SAFETY_TAGS` (443), `STV` (444), `STNAME` (445), `STATUS` (446), `ACH` (447) | `constants.json` → `engines/reference.py` | Scoring weights and labels. |
| `FEAT` (450), `NAMEWORD` (610), `NOTNAME` (609) | `engines/patterns.py`, `document_processing/manual.py` | Manual feature regexes (subject / positive patterns per strategy). |
| `BASES` (711) | `constants.json` → `reference.BASES` | Text for each point basis (note, upload help, method). |
| `SAMPLE_MANUAL` (472), `SAMPLE_UNMAPPED` (491), `SAMPLE_VERIFIED` (492), `sampleBills()` (494) | `engines/data/sample_site.json`, `engines/sample.py` | Citadines Trafalgar Square demonstration data. Only the demonstration building uses it. |
| `BRAND` (1266) | `engines/data/brand.json` | Report branding. |
| `GASU` (1501), `WATU` (1560), `gasFactor` (1502), `watFactor` (1561) | `document_processing/bills.py` | Gas units converted to kWh (therm 29.3071, SCM/m³ 10.55, MMBtu 293.071, GJ 277.778, MJ 0.27778, CCF 29.31); water units converted to kL (m³ 1, CCF 2.8317, kgal 3.78541, gal 0.00378541, L 0.001). |
| Currency select, NABERS types, finance form defaults | `constants.json` → `CURRENCIES`, `NABERS_TYPES`, `FINANCE_DEFAULTS` | |

## 2. Analysis functions

| Original (line) | Now (after the Phase 05 package split) |
|---|---|
| `analyse` (843) | `engines/core/analysis.py::analyse` |
| `loadWB` (518) | `engines/airah/catalogue.py::load_wb` |
| `sampleStatus` (526), `siteStatusFromWB` (527) | `engines/airah/catalogue.py::sample_status`, `site_status_from_wb` |
| `freshBasis` (801) | `engines/airah/catalogue.py::default_workbook`, `fresh_status` |
| `autoNA` (703) | `engines/core/features.py::auto_na` |
| `feature` (696), `sentences` (695) | `engines/core/features.py::feature`, `sentences` |
| `energySource` (686) | `engines/energy/baseline.py::energy_source` |
| Baseline section of `analyse` (rows, gas, water, rate, LF, EUI) | `engines/energy/baseline.py::baseline` |
| Strategy saving model inside `analyse` | `engines/energy/savings.py::parse_save`, `strategy_energy`, `combine_savings` |
| `finance` (1022) | `engines/financial/finance.py::assumptions`, `finance` |
| `nabStars` (666), `nabers` (678) | `engines/nabers/rating.py::nab_stars`, `nabers` |
| `buildG36WB` (775), `sampleStatusG36` (793), `applyG36Status` (825) | `engines/ashrae_g36/catalogue.py` |
| `g36Equip` (751), `g36CondOK` (752), `g36Applicable` (761), `g36Sub` (766), `g36Role` (768), `g36Prep` (770), `g36ClauseOn` (773), `g36Clauses` (830) | `engines/ashrae_g36/catalogue.py`, `engines/ashrae_g36/clauses.py`, `engines/patterns.py::g36_cond_ok` |
| `run` (1380): analyse, then finance, then NABERS | `engines/pipeline.py::run` |
| `useBasis`, `stashBasis`, `setBasis`, `withBasis` (802–805) | Per-framework rows in `point_mappings` / `matrix_uploads`; framework is chosen per API call. |

## 3. Document parsing

| Original (line) | Now |
|---|---|
| `parseBills` (530), `parseBillText` (1429), `numAfter` (1419), `findDates` (1406), `monthKey` (1417), `ym` (1405), `billsToCsv` (1467), `loadBillFiles` (1471) | `document_processing/bills.py`, `document_processing/dates.py`; uploads in `processors/` |
| `parseGas` (1503), `parseGasText` (1516), `loadGasFiles` (1536) | `document_processing/bills.py::parse_gas`, `parse_gas_text`, `merge_gas` |
| `parseWater` (1562), `parseWaterText` (1575), `loadWaterFiles` (1595) | `document_processing/bills.py::parse_water`, `parse_water_text`, `merge_water` |
| `parseManual` (541), `extractEnergy` (556), `parseSite` (632), `findBuildingName` (616), `cleanName` (611), `okName` (615), `fillSite` (650) | `document_processing/manual.py`; provenance per fact in `processors/manual_processor.py` |
| `readMatrix` (1618), `readG36Status` (813) | `document_processing/matrix.py::read_matrix`, `read_g36_status` |
| `ptFile` handler (1640), `norm` (514) | `document_processing/pointlist.py::match_point_list` |
| `readPdf` (1397), `readPdfPages` (1461), `readText` (1396) | `processors/pdf_processor.py` (PyMuPDF, pdfplumber fallback), `document_processing/pdf_text.py` |

## 4. Reports

| Original (line) | Now |
|---|---|
| `renderOne` (1153), `qaBlock` (1069), `nabBlock` (668), `sboard` (1017), `layerRows` (1010), `whyLine` (1011), `niceTop` (1066), `shortN` (1067), `starRow`/`starTxt` (667/685), `srcTxt` (694), `brandHead`/`brandFoot` (1267/1268) | `reports/templates/exec.html`, `reports/templates/_macros.html`, `reports/render.py::View` |
| `renderGap` (1325), `gapTable` (1324), `tbl` (1323), `ptLab`/`ptS` (839/840) | `reports/templates/gap.html`, `reports/render.py::View` |
| `reportHtml` (1277), `reportPdf` (1284), `repFile` (1271), `offer` (1272), `wireDownloads` (1318), `wireGapDownloads` (1311) | `reports/report_service.py` (stored, versioned HTML and PDF), `frontend/js/reports.js` |
| `fmt`, `money`, `short`, `pct` (505–508), `sevColor`, `sevChip`, `prioChip`, `stChip` (509–512), `esc` (503), `num` (501), `clamp` (502) | `engines/jsutil.py::Fmt`, `num`, `clamp`; `reports/render.py` chip helpers |

## 5. Interface functions (frontend only, no calculations)

| Original (line) | Now |
|---|---|
| `renderReg` (1128), `fillReg` (1147), `mxSummary` (1359), `updateBasisUI` (806) | `frontend/js/points.js`, `frontend/js/matrices.js` |
| `updateChips` (1365) | Chip state computed by `services/profile_service.py::state`, shown by `frontend/js/buildings.js` / `utilities.js` |
| `wireDrop` (1389), `toast` (513), `showTab` (1671), `copy`/`selectEl` (1673/1675), `hideBanner` (1635) | `frontend/js/util.js` |

## 6. Formulas, weights and defaults (unchanged except the two approved changes noted below)

**Site inputs (`site_inputs`).** These are the defaults used when a field is blank. Reports list them as assumed values.
- Occupied hours default to 60 h/week.
- The EUI benchmark defaults to 160 kWh/m²·yr.
- The HVAC share defaults to 55%.
- The energy rate defaults to 8 per kWh. It is used only when bills have no cost. The original also used it whenever the billed rate was 0.5 per kWh or less (line 858); that was changed with approval (see `VALIDATION.md`, D1).
- The gas share for heating defaults to 80%.
- Missing floor area is not assumed. It stays undefined, and intensity and NABERS are skipped.

**Point values (`STV`).** Not mapped = 0, mapped = 0.75, verified = 1, N/A = excluded.

**Layer scores (0–100).** The overall score is the mean of the five layers.
- **Design, AIRAH:** 40% role completeness, 15% documentation (guard-rails, fallback, KPI, commissioning test), 15% write-conflict arbitration (rules that are defined but unconfirmed count 0.7), and 30% manual-versus-design agreement.
- **Design, G36:** 30% role completeness, 15% documentation, 15% arbitration, 25% agreement, and 15% G36 §5 clause readiness.
- **System:** 60% saving-weighted domain delivery plus 40% energy outcome. Domain delivery uses the `ACH` weights: active 1, unverified 0.7, ready 0.3, partial 0.15, blocked 0. The energy outcome averages the EUI score and the load-factor score.
- **Subsystem:** point coverage per subsystem, weighted by point use: `Σ cov·w / Σ w`.
- **Sensor:** `0.7 × role-weighted read coverage + 0.3 × verified share of read points`.
- **Control:** `0.35 × output coverage + 0.25 × closed-loop share + 0.2 × safety-point share + 0.2 × active share`.

**Strategy readiness.**
- Status is set by readiness: ready when `rd ≥ 0.7`, partial when `rd ≥ 0.45`, otherwise blocked.
- If the manual confirms the strategy is running, status is active (all points verified) or unverified.

**Savings.**
- Saving = OEH guide maximum (the `save` text) × base load × realisation.
- Base loads are fractions of HVAC kWh: chillers 55%, pre-treatment 55% × 25%, condenser fans 4%, CW pumps 5%, pumps 8%, ventilation 11%, fans 22%, and carpark/CO fans 3% of site kWh.
- Realisation is 35% for control strategies and 8% for management strategies.
- Savings combine multiplicatively, `total × (1 − Π(1 − min(0.9, part/total)))`, with caps: electricity at 30% of annual, gas at 30% of annual, and water at 40% of the cooling-tower share.
- Gas savings use the heating share for HVAC, boiler and heat bases, and 30% of it for ventilation. Water savings scale with the cooling-tower share.

**Finance (`finance`).**
- Capital (capex) is costed by phase. Each missing point is costed once, at the cost-per-point, in the first phase that needs it, plus commissioning per strategy.
- A phase 0 for missing safety points comes first. A tariff and power-quality phase comes last, with the APFC cost added when a power-factor gap exists.
- No-capex mode zeroes the point, commissioning and tariff costs.
- Cash flow: year 0 is the capex. In year 1 savings are at 60% while phases roll out. From year 2 savings escalate at the tariff escalation rate, and the platform fee (fee per m² × area) is flat.
- NPV is computed at the discount rate. IRR is found by 80 bisection steps between −99% and 500%, and only when capex > 0 and the NPV changes sign.
- Payback is interpolated on the cumulative cash flow, and is 0 when capex = 0 and net > 0.
- Carbon = kWh × grid factor + gas kWh × gas factor. A blank grid factor uses the form default, 0.208. The original used 0.71 here; that was changed with approval (see `VALIDATION.md`, D2).
- The analysis period is clamped to 1–25 years.

**NABERS (indicative, not an official rating).**
- Stars = `floor((5 − 2·(x − 1))·2)/2`, clamped to 0–6, where `x` = kWhe/m² ÷ the 5-star reference.
- Gas is converted to electricity-equivalent kWh by the ratio of the gas and grid emission factors (0.9 when the grid factor is 0).

## 7. Sample data

The Citadines Trafalgar Square data has these parts:
- the December 2024 audit manual;
- 12 months of 2023 electricity bills;
- the sample point statuses (`SAMPLE_UNMAPPED` and `SAMPLE_VERIFIED`, with G36 statuses derived from them by hash);
- the site defaults.

It is loaded only by `POST /api/v1/demo` (when `ENABLE_DEMO=true`). That creates a building flagged `is_demo`, and every report for it carries a "Demonstration dataset" watermark. New buildings start with every point "Not mapped", and the original's sample statuses are never applied to them.

## 8. Regression baselines

`backend/scripts/js_baselines.py` loads `legacy/original.html` in headless Chromium, injects `scripts/js_harness.js`, and runs 14 scenarios through the original JavaScript. Before loading, it applies the approved methodology changes (`APPROVED_CHANGES`: D1 and D2 in `VALIDATION.md`) to an in-memory copy; the file itself is unchanged. The output goes to `backend/tests/fixtures/scenarios/`.

| Scenario | Exercises |
|---|---|
| `airah_sample`, `g36_sample` | The original boot state. The earlier `baseline_*.json` dumps hold the unmodified original's output; these differ from them only through approved change D1 (the billed rate). |
| `airah_manual_only` | Energy from the manual (no bills). |
| `airah_capex`, `airah_capex_custom_finance` | Phased capex, payback, IRR, custom finance inputs. |
| `airah_no_area_no_nabers` | Missing floor area (intensity skipped), NABERS off. |
| `airah_inr_hotel` | INR currency and locale, demand charges, user hours, the hotel NABERS reference. |
| `airah_gas_water` | Gas and water bills, heating share, cooling-tower share. |
| `airah_unmapped`, `g36_unmapped` | Every point "Not mapped" (the new-building start state). |
| `airah_pointlist_edits` | BMS point-list matching followed by manual status edits. |
| `airah_office_manual` | A different manual: heating, gas, carpark and water-cooled plant. |
| `g36_clause_status` | A filled G36 workbook with clause test results (pass promotes mapped points to verified). |
| `g36_office_capex` | G36 equipment applicability from a different manual, with capex. |

`backend/tests/test_engines_parity.py` runs each scenario through the Python engines. It compares site inputs, layer scores, headline energy figures, domain scores, point statuses after auto N/A, every strategy, every gap, subsystems, sensors and control, correlations, G36 clause coverage, finance (capex, NPV, IRR, payback, cash flow, phases) and NABERS. The relative tolerance is 0.5%; scores, statuses and texts must match exactly.

Python's `sum()` uses compensated float summation, while JavaScript's `reduce` does not. The engines therefore use `jsutil.jsum`, a plain left-to-right sum. Without it, ties in sorted lists (for example missing sensors ranked by the savings they unlock) can come out in a different order than in the original.
