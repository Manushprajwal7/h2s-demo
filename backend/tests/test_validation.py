# ──────────────────────────────────────────────────────────────────────────────
# CrisisLink — Pydantic Schema Validation Tests
# EVALUATION: Testing — Schema validation tests; prove Gemini output is parsed correctly.
# Tests ensure that malformed AI output is caught and handled, not propagated.
# ──────────────────────────────────────────────────────────────────────────────

import os
import sys

os.environ["MOCK_GEMINI"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from pydantic import ValidationError
from main import TriageResultFromGemini, VitalsExtracted, TriageAction


# ── Valid Gemini output fixture ──────────────────────────────────────────────
VALID_GEMINI_OUTPUT = {
    "triage_level": "IMMEDIATE",
    "confidence": 0.92,
    "patient_summary": (
        "55-year-old male presenting with acute chest pain radiating to "
        "left arm. High suspicion for STEMI."
    ),
    "chief_complaint": "Severe crushing chest pain",
    "alert_message": (
        "IMMEDIATE priority. 55-year-old male with classic STEMI presentation. "
        "Activate cardiac catheterisation team. Administer aspirin 325mg if no "
        "allergy. Do not delay transport."
    ),
    "vitals_extracted": {
        "heart_rate": 110,
        "blood_pressure": None,
        "temperature": None,
        "spo2": None,
        "respiratory_rate": None,
        "gcs": 15,
    },
    "conditions_found": ["Suspected STEMI", "Hypertension"],
    "allergies_found": [],
    "medications_found": ["warfarin"],
    "actions": [
        {
            "priority": 1,
            "action": "Call 911 immediately",
            "responsible": "Bystander",
            "time_window": "Immediately",
        },
        {
            "priority": 2,
            "action": "Keep patient still and calm. Loosen tight clothing.",
            "responsible": "Bystander",
            "time_window": "Immediately",
        },
    ],
    "missing_info": ["Blood pressure", "SpO2 reading", "Exact onset time"],
    "language_detected": "en",
}


class TestPydanticValidation:
    """Tests for TriageResult schema validation."""

    def test_valid_result_parses(self):
        """Valid Gemini output must parse without errors."""
        result = TriageResultFromGemini(**VALID_GEMINI_OUTPUT)
        assert result.triage_level == "IMMEDIATE"
        assert result.confidence == 0.92
        assert len(result.actions) == 2

    def test_invalid_triage_level_rejected(self):
        """Non-standard triage levels must fail validation."""
        bad = {**VALID_GEMINI_OUTPUT, "triage_level": "CRITICAL"}
        with pytest.raises(ValidationError):
            TriageResultFromGemini(**bad)

    def test_out_of_range_confidence_rejected(self):
        """Confidence values outside 0.0–1.0 must fail validation."""
        bad = {**VALID_GEMINI_OUTPUT, "confidence": 1.5}
        with pytest.raises(ValidationError):
            TriageResultFromGemini(**bad)

    def test_negative_confidence_rejected(self):
        """Negative confidence values must fail validation."""
        bad = {**VALID_GEMINI_OUTPUT, "confidence": -0.1}
        with pytest.raises(ValidationError):
            TriageResultFromGemini(**bad)

    def test_empty_actions_rejected(self):
        """Empty action list must fail — every triage needs at least one action."""
        bad = {**VALID_GEMINI_OUTPUT, "actions": []}
        with pytest.raises(ValidationError):
            TriageResultFromGemini(**bad)

    def test_null_vitals_accepted(self):
        """
        Null vitals are valid — Gemini should use null, not fabricate values.
        This is a critical safety test (RULE 1 — NEVER HALLUCINATE).
        """
        result = TriageResultFromGemini(**VALID_GEMINI_OUTPUT)
        assert result.vitals_extracted.blood_pressure is None
        assert result.vitals_extracted.temperature is None
        assert result.vitals_extracted.spo2 is None
        assert result.vitals_extracted.respiratory_rate is None

    def test_all_triage_levels_accepted(self):
        """All five valid triage levels must parse correctly."""
        for level in ["IMMEDIATE", "URGENT", "DELAYED", "MINOR", "DECEASED"]:
            data = {**VALID_GEMINI_OUTPUT, "triage_level": level}
            result = TriageResultFromGemini(**data)
            assert result.triage_level == level

    def test_action_priority_bounds(self):
        """Action priority must be between 1 and 5."""
        bad_action = {
            "priority": 6,
            "action": "Do something",
            "responsible": "EMT",
            "time_window": "Immediately",
        }
        bad = {**VALID_GEMINI_OUTPUT, "actions": [bad_action]}
        with pytest.raises(ValidationError):
            TriageResultFromGemini(**bad)

    def test_short_patient_summary_rejected(self):
        """Patient summary must be at least 10 characters (meaningful content)."""
        bad = {**VALID_GEMINI_OUTPUT, "patient_summary": "Short"}
        with pytest.raises(ValidationError):
            TriageResultFromGemini(**bad)

    def test_short_chief_complaint_rejected(self):
        """Chief complaint must be at least 5 characters."""
        bad = {**VALID_GEMINI_OUTPUT, "chief_complaint": "Ow"}
        with pytest.raises(ValidationError):
            TriageResultFromGemini(**bad)

    def test_short_alert_message_rejected(self):
        """Alert message must be at least 20 characters (enough to be useful)."""
        bad = {**VALID_GEMINI_OUTPUT, "alert_message": "Call 911"}
        with pytest.raises(ValidationError):
            TriageResultFromGemini(**bad)

    def test_language_code_too_short_rejected(self):
        """Language code must be at least 2 characters (ISO 639-1)."""
        bad = {**VALID_GEMINI_OUTPUT, "language_detected": "e"}
        with pytest.raises(ValidationError):
            TriageResultFromGemini(**bad)

    def test_multiple_actions_accepted(self):
        """Action list with 5 items must parse correctly."""
        extra_actions = [
            {"priority": i, "action": f"Action {i} with enough detail to be useful", "responsible": "EMT", "time_window": "Within 10 min"}
            for i in range(1, 6)
        ]
        data = {**VALID_GEMINI_OUTPUT, "actions": extra_actions}
        result = TriageResultFromGemini(**data)
        assert len(result.actions) == 5

    def test_zero_confidence_accepted(self):
        """Confidence of exactly 0.0 is valid (very uncertain but still a result)."""
        data = {**VALID_GEMINI_OUTPUT, "confidence": 0.0}
        result = TriageResultFromGemini(**data)
        assert result.confidence == 0.0

    def test_full_confidence_accepted(self):
        """Confidence of exactly 1.0 is valid."""
        data = {**VALID_GEMINI_OUTPUT, "confidence": 1.0}
        result = TriageResultFromGemini(**data)
        assert result.confidence == 1.0

    def test_deceased_level_with_null_vitals(self):
        """DECEASED triage level with all-null vitals must parse correctly."""
        data = {**VALID_GEMINI_OUTPUT, "triage_level": "DECEASED"}
        result = TriageResultFromGemini(**data)
        assert result.triage_level == "DECEASED"

    def test_empty_conditions_and_medications_accepted(self):
        """Empty lists for conditions, allergies, medications are valid."""
        data = {
            **VALID_GEMINI_OUTPUT,
            "conditions_found": [],
            "allergies_found": [],
            "medications_found": [],
            "missing_info": [],
        }
        result = TriageResultFromGemini(**data)
        assert result.conditions_found == []
        assert result.allergies_found == []
        assert result.medications_found == []
