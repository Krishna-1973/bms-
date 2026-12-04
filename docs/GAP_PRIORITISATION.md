# Gap prioritisation and evidence status rules

**Status: proposed, for approval.** These rules add labels next to the original engine's output. They do not change any score, readiness value, savings figure or the engine's own High / Medium / Low priority. Where a rule below would need a methodology change to the engine, it is listed under "Not changed" instead.

Code: `backend/app/engines/evidence_status.py`, `backend/app/engines/gaps/prioritise.py`, `backend/app/services/conflicts.py`, `backend/app/engines/ashrae_g36/clause_findings.py`.

## 1. Evidence status

### Points (from the point register)

| Register status | Evidence status |
| --- | --- |
| 2 Verified | VERIFIED |
| 1 Mapped (by a person, a filled matrix, or a point-list tag match) | MAPPED_UNVERIFIED |
| 3 Not applicable (by a person or the engine's auto N/A) | NOT_APPLICABLE |
| 0 Not mapped | MISSING |

A point-list tag match is flagged `auto_mapped` and is never VERIFIED. A person must verify the point on site.

### Requirements (an AIRAH strategy, a G36 clause, a row of an imported requirement set)

The rules are applied in this order:

1. The requirement is out of scope, or every one of its points is N/A: **NOT_APPLICABLE**.
2. A conflict rule (section 3) fires for it: **CONFLICTING**.
3. Every live point is verified, and for G36 a passing clause test is recorded: **VERIFIED**.
4. Every live point is mapped or verified: **MAPPED_UNVERIFIED**. For G36 this also covers points that are verified when no passing test is recorded.
5. A document describes the requirement but points are missing (AIRAH: the manual's feature check is "yes"): **INFERRED**.
6. Otherwise: **MISSING**.

Confidence (the model's confidence in its reading of an excerpt) is reported separately and never changes a status.

## 2. Gap categories (engine gaps)

Each gap keeps its engine priority. The category column adds Critical and Informational:

| Rule | Category | Condition |
| --- | --- | --- |
| G1-safety-point | Critical | The gap is a missing sensor or write point whose role in the matrix is Safety, or whose description names freeze, low limit, high static, smoke, fire, emergency or life safety |
| G1-safety-layer | Critical | The engine reports the AI safety layer incomplete |
| G2-engine-high | High | Engine priority High |
| G3-engine-medium | Medium | Engine priority Medium |
| G5-documentation-only | Informational | Engine priority Low, design layer (D), no annual value and no unlock value, and not conflicting |
| G4-engine-low | Low | Any other Low |

The order of priority is G1, then G2/G3, then G5, then G4.

Evidence status of a gap:

* A strategy gap takes its strategy's status.
* An energy-performance gap (EUI, power factor, contract demand) is VERIFIED when it comes from utility bills, INFERRED when it comes from manual figures, and MISSING when there are neither.
* A design conflict (an output written by several strategies, hard-coded manual values, a set point outside the design band) is CONFLICTING.
* "Mapped sensors not verified" is MAPPED_UNVERIFIED.
* Anything else is MISSING.

## 3. Conflicting evidence

| Rule | Condition |
| --- | --- |
| K1-manual-vs-register | The manual describes a strategy as in use, but a person has marked every one of its output points N/A |
| K2-test-vs-points | A G36 clause test is recorded as passed, but points the clause needs are not mapped |
| K3-facts-disagree | Two documents give different values for the same building fact (numeric tolerance 2 %), and neither is rejected |
| K4-equipment-vs-basis | Equipment confirmed in the inventory has no enabled G36 equipment group in the manual text, so its points were set N/A automatically |

Conflicts are reported for a person to resolve. They are never resolved automatically.

## 4. AI finding severity

The model proposes a severity, which is stored as `ai_severity` and not used. The severity used (`rule_severity`) comes from the finding's validated evidence status:

| Rule | Severity | Condition |
| --- | --- | --- |
| F0-no-gap | Informational | VERIFIED or NOT_APPLICABLE |
| F1-safety | Critical | MISSING or CONFLICTING, and the requirement or a referenced point is safety-related |
| F2-conflict | High | CONFLICTING |
| F3-linked-gap | High | MISSING, and the strategy has an engine gap categorised Critical or High |
| F4-missing | Medium | MISSING |
| F5-unverified | Low | MAPPED_UNVERIFIED |
| F6-inferred | Low | INFERRED |

Priority follows from severity: Critical is Immediate, High is Short term, Medium is Medium term, and Low or Informational is Long term.

Before severity is assigned, the model's evidence status is capped by the deterministic one:

* The model cannot raise MAPPED_UNVERIFIED to VERIFIED.
* VERIFIED needs a quoted citation and no auto-mapped points.
* NOT_APPLICABLE against a requirement the analysis treats as applicable becomes CONFLICTING.
* When the deterministic status is CONFLICTING, the finding is CONFLICTING.

Every change is recorded in the finding's `validation_notes`.

## 5. Not changed (needs explicit approval)

* The engine's High / Medium / Low priority thresholds and its gap list.
* Readiness weights, strategy status thresholds (0.7 / 0.45) and the savings model.
* G36 clause readiness in the design score still counts point-ready clauses only. Test records do not affect the score.
