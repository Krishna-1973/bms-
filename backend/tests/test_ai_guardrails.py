"""The guardrails around the local model, exercised with the Ollama test double (tests/ollama_double.py): model
selection and fallback, structured-output validation with a retry limit, citation checks, refusal of invented points,
equipment and figures, the deterministic status cap, the documented severity rules and the conflict detector."""
from __future__ import annotations

import uuid

import pytest
from ollama_double import FALLBACK, PRIMARY

from app.ai import citations, registry, structured
from app.ai.retrieval import Hit
from app.ai.schemas import ClassificationResponse, Finding, FindingsResponse
from app.engines import evidence_status as ev
from app.engines.gaps import finding_severity
from app.engines.gaps.prioritise import categorise_gap
from app.models import DocumentChunk, EquipmentItem
from app.reports import narrative
from app.services import conflicts
from app.services.findings_service import cap_status, validator

V = {"filename": "x.pdf", "rule_guess": "other", "evidence": "(none)"}
CLS = {"kind": "functional_description", "title": "AHU-1 sequence", "confidence": 0.9, "reason": "describes a sequence",
       "evidence": []}


def _hit(text: str, name: str = "FD.pdf", page: int | None = 2) -> Hit:
    c = DocumentChunk(id=uuid.uuid4(), document_id=uuid.uuid4(), building_id=uuid.uuid4(), ordinal=0, text=text, page=page,
                      token_estimate=len(text) // 4 + 1)
    return Hit(chunk=c, score=1.0, document_name=name)


# ---------------------------------------------------------------- model selection

def test_primary_model_selected(fake_ollama):
    st = registry.status(refresh=True)
    assert st.reachable and st.chat_model == PRIMARY and st.embedding_available and not st.reason


def test_fallback_model_when_primary_missing(fake_ollama):
    fake_ollama.models = [FALLBACK, "bge-m3"]
    st = registry.status(refresh=True)
    assert st.chat_model == FALLBACK and st.as_dict()["using_fallback"]


def test_unavailable_when_no_model_or_server(fake_ollama):
    fake_ollama.models = ["bge-m3"]
    st = registry.status(refresh=True)
    assert not st.chat_available and "Not installed" in (st.reason or "")
    fake_ollama.down = True
    st = registry.status(refresh=True)
    assert not st.reachable and "not reachable" in (st.reason or "")
    gen = structured.generate(None, "classification", ClassificationResponse, V)
    assert not gen.ok and gen.outcome == "unavailable"


def test_ai_disabled_never_calls_the_server(fake_ollama, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "ai_enabled", False)
    registry.clear_cache()
    gen = structured.generate(None, "classification", ClassificationResponse, V)
    assert gen.outcome == "unavailable" and not fake_ollama.calls


# ---------------------------------------------------------------- structured output

def test_invalid_json_is_retried_then_accepted(fake_ollama):
    fake_ollama.reply("this is not json", CLS)
    gen = structured.generate(None, "classification", ClassificationResponse, V)
    assert gen.ok and gen.attempts == 2 and gen.data.kind == "functional_description"
    retry = fake_ollama.calls[1]["messages"]
    assert retry[-1]["role"] == "user" and "rejected" in retry[-1]["content"]


def test_rejected_after_retry_limit(fake_ollama):
    fake_ollama.reply("nope", {"kind": "not-a-kind"}, {"kind": "functional_description"})
    gen = structured.generate(None, "classification", ClassificationResponse, V)
    assert not gen.ok and gen.data is None and gen.attempts == 3
    assert gen.error and gen.error.startswith("Rejected after 3 attempt(s)")


def test_caller_validation_errors_are_sent_back(fake_ollama):
    fake_ollama.reply(CLS, CLS)
    seen = []

    def check(r: ClassificationResponse) -> list[str]:
        seen.append(r)
        return ["citation 1: chunk_id x is not one of the excerpts given"] if len(seen) == 1 else []

    gen = structured.generate(None, "classification", ClassificationResponse, V,
                              validate=check)
    assert gen.ok and gen.attempts == 2
    assert "chunk_id x is not one of the excerpts" in fake_ollama.calls[1]["messages"][-1]["content"]


def test_fallback_used_when_primary_chat_fails(fake_ollama):
    fake_ollama.fail_chat = {PRIMARY}
    fake_ollama.reply(CLS)
    gen = structured.generate(None, "classification", ClassificationResponse, V)
    assert gen.ok and gen.model == FALLBACK


def test_every_call_is_logged(fake_ollama, db):
    fake_ollama.reply("bad", "bad", "bad")
    gen = structured.generate(db, "classification", ClassificationResponse, V)
    db.flush()
    from app.models import AiTask
    row = db.get(AiTask, gen.task_id)
    assert row is not None and row.outcome == "invalid" and row.attempts == 3 and row.prompt_version


# ---------------------------------------------------------------- citations

def test_quote_matching_is_normalised_but_exact():
    text = "The supply air temperature setpoint is reset between 12 °C and 18 °C based on cooling requests."
    assert citations.quote_in("supply air  temperature setpoint is RESET", text)
    assert citations.quote_in("The supply air temperature … based on cooling requests", text)
    assert not citations.quote_in("supply air temperature is fixed", text)
    assert not citations.quote_in("reset", text)  # too short to be evidence


def test_resolve_only_accepts_retrieved_chunks():
    h = _hit("Duct static pressure is reset using trim and respond logic.")
    hits = citations.hit_map([h])
    from app.ai.schemas import Citation
    ok, errs = citations.resolve([Citation(chunk_id=str(h.chunk.id), quote="reset using trim and respond")], hits)
    assert len(ok) == 1 and not errs and ok[0].page == 2 and ok[0].document_name == "FD.pdf"
    _, errs = citations.resolve([Citation(chunk_id=str(uuid.uuid4()), quote="reset using trim and respond")], hits)
    assert "not one of the excerpts" in errs[0]
    _, errs = citations.resolve([Citation(chunk_id=str(h.chunk.id), quote="pressure is fixed at 400 Pa")], hits)
    assert "not in excerpt" in errs[0]


# ---------------------------------------------------------------- findings validator

def _target():
    item = {"n": 3, "name": "Master AHU supply air temperature", "evidence_status": ev.MAPPED_UNVERIFIED,
            "points": [{"tag": "AI-SAT", "status": ev.MAPPED_UNVERIFIED}, {"tag": "AO-CHWV", "status": ev.MISSING}]}
    return {"kind": "strategy", "key": "S03", "ref": "OEH #3", "item": item}


def _finding(**kw) -> Finding:
    base = {"framework": "AIRAH", "requirement_reference": "OEH #3", "equipment": "", "finding_title": "SAT reset not evidenced",
            "expected_condition": "SAT reset by zone demand", "actual_condition": "Sequence describes a reset",
            "gap_description": "Reset logic not verified on site", "severity": "Medium", "priority": "Medium term",
            "evidence": [], "confidence": 0.6, "verification_status": "MISSING", "recommended_action": "Trend and test",
            "verification_method": "Functional test", "points_referenced": ["AI-SAT"]}
    return Finding.model_validate(base | kw)


def test_validator_accepts_a_grounded_finding():
    h = _hit("AHU-1 supply air temperature is reset between limits by zone cooling requests.")
    check = validator(_target(), "AIRAH", citations.hit_map([h]), {"AI-SAT", "AO-CHWV"}, {"AI-SAT", "AO-CHWV", "AI-OAT"},
                      [EquipmentItem(name="AHU-1", equipment_code="AHU-1", equipment_type="ahu")])
    f = _finding(evidence=[{"chunk_id": str(h.chunk.id), "quote": "supply air temperature is reset between limits"}],
                 verification_status="INFERRED", equipment="AHU-1")
    assert check(FindingsResponse(findings=[f])) == []


@pytest.mark.parametrize(("change", "error"), [
    ({"points_referenced": ["AI-FAKE"]}, "points not in this requirement"),
    ({"gap_description": "AI-OAT is unused"}, "names points outside this requirement"),
    ({"equipment": "Chiller 9"}, "equipment 'Chiller 9' is not in the inventory"),
    ({"recommended_action": "Saves £12,000 a year"}, "remove cost / energy figures"),
    ({"verification_status": "VERIFIED"}, "a citation is required"),
])
def test_validator_refuses_invented_content(change, error):
    check = validator(_target(), "AIRAH", {}, {"AI-SAT", "AO-CHWV"}, {"AI-SAT", "AO-CHWV", "AI-OAT"}, [])
    errs = check(FindingsResponse(findings=[_finding(**change)]))
    assert any(error in e for e in errs), errs


def test_validator_repairs_bookkeeping_fields():
    """Framework, requirement reference and unlisted (valid) points are set, not rejected: the content is unchanged."""
    check = validator(_target(), "AIRAH", {}, {"AI-SAT", "AO-CHWV"}, {"AI-SAT", "AO-CHWV", "AI-OAT"}, [])
    f = _finding(framework="G36", requirement_reference="OEH #7", gap_description="AO-CHWV is missing")
    assert check(FindingsResponse(findings=[f])) == []
    assert f.framework == "AIRAH" and f.requirement_reference == "OEH #3"
    assert set(f.points_referenced) == {"AI-SAT", "AO-CHWV"}


@pytest.mark.parametrize(("claimed", "det", "cited", "auto", "final"), [
    ("VERIFIED", ev.MAPPED_UNVERIFIED, True, True, ev.MAPPED_UNVERIFIED),   # auto-mapped is never verified
    ("VERIFIED", ev.MAPPED_UNVERIFIED, False, False, ev.MAPPED_UNVERIFIED),  # no quoted evidence
    ("VERIFIED", ev.MISSING, True, False, ev.MISSING),                     # register does not support it
    ("NOT_APPLICABLE", ev.MISSING, True, False, ev.CONFLICTING),            # applicable requirement
    ("MAPPED_UNVERIFIED", ev.CONFLICTING, True, False, ev.CONFLICTING),
    ("INFERRED", ev.MISSING, True, False, ev.INFERRED),                     # cited inference is kept, labelled
    ("MISSING", ev.VERIFIED, False, False, ev.MISSING),
])
def test_status_is_capped_by_deterministic_evidence(claimed, det, cited, auto, final):
    assert cap_status(claimed, det, cited, auto)[0] == final


# ---------------------------------------------------------------- severity rules (docs/GAP_PRIORITISATION.md)

@pytest.mark.parametrize(("status", "safety", "linked", "sev", "rule"), [
    (ev.VERIFIED, True, "Critical", "Informational", "F0-no-gap"),
    (ev.MISSING, True, None, "Critical", "F1-safety"),
    (ev.CONFLICTING, False, None, "High", "F2-conflict"),
    (ev.MISSING, False, "High", "High", "F3-linked-gap"),
    (ev.MISSING, False, "Low", "Medium", "F4-missing"),
    (ev.MAPPED_UNVERIFIED, True, None, "Low", "F5-unverified"),
    (ev.INFERRED, False, None, "Low", "F6-inferred"),
])
def test_finding_severity_rules(status, safety, linked, sev, rule):
    assert finding_severity(status, safety=safety, linked_category=linked) == (sev, rule)


def test_gap_category_rules():
    by_tag = {"DI-FIRE": {"desc": "Fire alarm interlock"}, "AI-RAT": {"desc": "Return air temperature"}}
    assert categorise_gap({"title": "Sensor DI-FIRE not mapped", "priority": "Low"}, by_tag, {}, ev.MISSING)[0] == "Critical"
    assert categorise_gap({"title": "Sensor AI-RAT not mapped", "priority": "High"}, by_tag, {}, ev.MISSING) == ("High", "G2-engine-high")
    assert categorise_gap({"title": "Narrative missing", "layer": "D", "cost": 0, "unlock": 0}, by_tag, {}, ev.MISSING) == \
        ("Informational", "G5-documentation-only")
    assert categorise_gap({"title": "Sensor AI-RAT not mapped", "priority": "Low", "layer": "N", "cost": 5}, by_tag, {}, ev.MISSING) \
        == ("Low", "G4-engine-low")


# ---------------------------------------------------------------- conflicts

def test_fact_conflicts_need_two_documents_and_a_real_difference():
    a = {"field": "floor_area", "value": "6000", "numeric_value": 6000.0, "unit": "m2", "document_id": "d1", "source_name": "Manual"}
    b = {"field": "floor_area", "value": "7200", "numeric_value": 7200.0, "unit": "m2", "document_id": "d2", "source_name": "Audit"}
    near = b | {"numeric_value": 6050.0, "value": "6050"}
    same_doc = b | {"document_id": "d1"}
    assert [c["rule"] for c in conflicts.fact_conflicts([a, b])] == ["K3-facts-disagree"]
    assert conflicts.fact_conflicts([a, near]) == []          # within the 2 % tolerance
    assert conflicts.fact_conflicts([a, same_doc]) == []      # one document
    assert conflicts.fact_conflicts([a, b | {"verification_status": "rejected"}]) == []


def test_register_and_test_record_conflicts():
    s = {"n": 4, "name": "Chiller staging", "manual": {"state": "yes", "quote": "chillers are staged"},
         "points": [{"tag": "DO-CH1", "role": "Output"}, {"tag": "DO-CH2", "role": "Output"}]}
    st = {"DO-CH1": {"s": 3, "user": True}, "DO-CH2": {"s": 3, "user": True}}
    assert conflicts.strategy_conflicts([s], st)[0]["id"] == "K1-S4"
    assert conflicts.strategy_conflicts([s], {"DO-CH1": {"s": 3, "user": True}, "DO-CH2": {"s": 1}}) == []
    c = {"id": "G36-5.16.2", "ref": "5.16.2", "evidence_status": "CONFLICTING", "test": "pass", "test_record": "pass",
         "missing": ["AI-SAT"]}
    assert conflicts.clause_conflicts([c])[0]["rule"] == "K2-test-vs-points"
    eq = [{"id": 1, "name": "CH-1", "equipment_type": "chiller", "verification_status": "confirmed"}]
    assert conflicts.equipment_conflicts(eq, {"CHW": False, "AHU-MZ": True})[0]["rule"] == "K4-equipment-vs-basis"
    assert conflicts.equipment_conflicts(eq, {"CHW": True}) == []


# ---------------------------------------------------------------- narrative text checks

def test_narrative_figures_only_through_placeholders():
    keys = {"overall_score", "annual_savings"}
    assert narrative._check_text("The overall score is {{overall_score}} out of 100.", keys) == []
    assert narrative._check_text("Savings of {annual_savings} are identified ({overall_score}/100).", keys) == []
    errs = narrative._check_text("The score is 54 and savings are £120,000.", keys)
    assert errs and "placeholders" in errs[0]
    assert "unknown placeholder {npv}" in narrative._check_text("NPV is {{npv}}.", keys)[0]
    assert narrative._check_text("The building is fully compliant with Guideline 36.", keys)
    assert narrative._check_text("Guideline 36 section 5.16 and OEH #3 apply.", keys) == []


def test_narrative_fill_escapes_and_bolds_engine_values():
    out = str(narrative.fill("Score {{overall_score}} <script>", {"overall_score": "54"}))
    assert out == "Score <b>54</b> &lt;script&gt;"
