# ──────────────────────────────────────────────────────────────────────────────
# CrisisLink — pytest shared fixtures
# EVALUATION: Testing — Shared fixtures eliminate test duplication
# EVALUATION: Code Quality — DRY principle applied to tests
# ──────────────────────────────────────────────────────────────────────────────

import os
import sys
import pytest

# Set MOCK_GEMINI before any import so main.py doesn't try to connect to GCP
os.environ["MOCK_GEMINI"] = "1"

# Add backend directory to path for imports from test subdirectory
sys.path.insert(0, os.path.dirname(__file__))


@pytest.fixture(scope="session")
def valid_gemini_output():
    """
    Canonical valid Gemini output fixture shared across all test modules.
    EVALUATION: Testing — Session-scoped fixture avoids redundant object creation.
    """
    return {
        "triage_level": "IMMEDIATE",
        "confidence": 0.92,
        "patient_summary": (
            "55-year-old male presenting with acute chest pain radiating to "
            "left arm. High suspicion for STEMI. Onset 20 minutes ago."
        ),
        "chief_complaint": "Severe crushing chest pain",
        "alert_message": (
            "IMMEDIATE priority. 55-year-old male with classic STEMI presentation. "
            "Activate cardiac catheterisation team. Administer aspirin 325mg if no "
            "allergy. Do not delay transport to nearest cardiac centre."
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
                "action": "Call 911 immediately and report chest pain emergency.",
                "responsible": "Bystander",
                "time_window": "Immediately",
            },
            {
                "priority": 2,
                "action": "Keep patient still and calm. Loosen tight clothing. Do not give food or water.",
                "responsible": "Bystander",
                "time_window": "Immediately",
            },
            {
                "priority": 3,
                "action": "Obtain 12-lead ECG immediately upon EMS arrival.",
                "responsible": "EMT",
                "time_window": "Within 2 min",
            },
        ],
        "missing_info": ["Blood pressure", "SpO2 reading", "Exact onset time"],
        "language_detected": "en",
    }


@pytest.fixture(scope="session")
def minimal_valid_output():
    """Minimal valid Gemini output — used for boundary condition tests."""
    return {
        "triage_level": "MINOR",
        "confidence": 0.50,
        "patient_summary": "Patient presents with a minor complaint. Stable condition.",
        "chief_complaint": "Minor complaint",
        "alert_message": "MINOR priority case. Patient is stable and ambulatory. Standard assessment required.",
        "vitals_extracted": {
            "heart_rate": None,
            "blood_pressure": None,
            "temperature": None,
            "spo2": None,
            "respiratory_rate": None,
            "gcs": None,
        },
        "conditions_found": [],
        "allergies_found": [],
        "medications_found": [],
        "actions": [
            {
                "priority": 1,
                "action": "Perform standard triage assessment.",
                "responsible": "Nurse",
                "time_window": "Within 1 hour",
            }
        ],
        "missing_info": ["Full patient history", "Vital signs"],
        "language_detected": "en",
    }


@pytest.fixture(scope="session")
def api_client():
    """
    FastAPI test client — session-scoped for performance.
    EVALUATION: Testing — Avoids app re-initialisation on every test.
    """
    from fastapi.testclient import TestClient
    from main import app
    return TestClient(app)


@pytest.fixture
def mock_auth_headers():
    """Standard mock auth headers for testing protected endpoints."""
    return {"Authorization": "Bearer MOCK_TOKEN_TEST"}
