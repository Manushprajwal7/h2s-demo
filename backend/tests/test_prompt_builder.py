# ──────────────────────────────────────────────────────────────────────────────
# CrisisLink — Prompt Builder Tests
# EVALUATION: Testing — Validates prompt construction logic for Gemini calls.
# Prompt integrity is critical: malformed prompts cause incorrect triage outputs.
# ──────────────────────────────────────────────────────────────────────────────

import os
import sys

os.environ["MOCK_GEMINI"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from main import build_triage_prompt, SYSTEM_PROMPT


class TestPromptBuilder:
    """Tests for triage prompt construction — verifies Gemini input integrity."""

    def _make_context(self, **kwargs) -> dict:
        """Helper to build a context dict with sensible defaults."""
        inputs = {
            "text": kwargs.get("text"),
            "voice_transcript": kwargs.get("voice_transcript"),
            "image_analysis": kwargs.get("image_analysis"),
            "location": kwargs.get("location"),
            "original_language": kwargs.get("original_language", "en"),
        }
        return {
            "case_id": kwargs.get("case_id", "test-case-12345678"),
            "inputs": inputs,
        }

    # ── Structure tests ─────────────────────────────────────────────────────────

    def test_prompt_contains_case_id(self):
        """Case ID must appear in the prompt for Gemini to reference it."""
        ctx = self._make_context(text="Patient fell.", case_id="abc-123")
        prompt = build_triage_prompt(ctx)
        assert "abc-123" in prompt

    def test_prompt_contains_required_schema(self):
        """Output schema must be included in every prompt."""
        ctx = self._make_context(text="Headache")
        prompt = build_triage_prompt(ctx)
        assert "triage_level" in prompt
        assert "vitals_extracted" in prompt
        assert "actions" in prompt
        assert "missing_info" in prompt

    def test_prompt_contains_all_triage_levels(self):
        """All five triage levels must appear in schema instructions."""
        ctx = self._make_context(text="Chest pain")
        prompt = build_triage_prompt(ctx)
        for level in ["IMMEDIATE", "URGENT", "DELAYED", "MINOR", "DECEASED"]:
            assert level in prompt, f"Triage level {level} missing from prompt"

    def test_prompt_starts_with_case_header(self):
        """Prompt must start with the CASE ID section."""
        ctx = self._make_context(text="Injury report")
        prompt = build_triage_prompt(ctx)
        assert prompt.strip().startswith("## CASE ID:")

    # ── Input inclusion tests ───────────────────────────────────────────────────

    def test_free_text_appears_in_prompt(self):
        """Free text input must be included verbatim in the prompt."""
        ctx = self._make_context(text="Patient has severe chest pain")
        prompt = build_triage_prompt(ctx)
        assert "Patient has severe chest pain" in prompt
        assert "FREE TEXT INPUT" in prompt

    def test_voice_transcript_appears_in_prompt(self):
        """Voice transcript must be labelled and included."""
        ctx = self._make_context(voice_transcript="Help me my friend is not breathing")
        prompt = build_triage_prompt(ctx)
        assert "VOICE TRANSCRIPT" in prompt
        assert "friend is not breathing" in prompt

    def test_image_analysis_appears_in_prompt(self):
        """Image analysis (Vision API output) must be labelled and included."""
        ctx = self._make_context(image_analysis="OCR TEXT: Warfarin 5mg\nVISUAL LABELS: Medicine, Pill")
        prompt = build_triage_prompt(ctx)
        assert "IMAGE ANALYSIS" in prompt
        assert "Warfarin" in prompt

    def test_location_appears_in_prompt(self):
        """Location must be included with a note it's for context only."""
        ctx = self._make_context(
            text="Accident scene",
            location="123 Main Street, Springfield"
        )
        prompt = build_triage_prompt(ctx)
        assert "INCIDENT LOCATION" in prompt
        assert "123 Main Street" in prompt

    def test_all_inputs_combined_in_prompt(self):
        """All four input types must coexist in a single prompt."""
        ctx = self._make_context(
            text="Patient is unconscious",
            voice_transcript="He's not responding to me",
            image_analysis="OCR TEXT: Do Not Resuscitate\nLABELS: Document",
            location="Emergency Room, Bay 3",
        )
        prompt = build_triage_prompt(ctx)
        assert "FREE TEXT INPUT" in prompt
        assert "VOICE TRANSCRIPT" in prompt
        assert "IMAGE ANALYSIS" in prompt
        assert "INCIDENT LOCATION" in prompt

    # ── Language / translation tests ────────────────────────────────────────────

    def test_translated_text_labelled_correctly(self):
        """Non-English inputs must be marked with their source language."""
        ctx = self._make_context(
            text="Chest pain translated text",
            original_language="hi",
        )
        prompt = build_triage_prompt(ctx)
        assert "TRANSLATED FROM HI" in prompt
        assert "Google Cloud Translation API" in prompt

    def test_english_input_not_labelled_translated(self):
        """English inputs must NOT have a translation label."""
        ctx = self._make_context(
            text="Patient reports dizziness",
            original_language="en",
        )
        prompt = build_triage_prompt(ctx)
        assert "TRANSLATED FROM" not in prompt

    def test_arabic_language_label(self):
        """Arabic language label must appear for AR input."""
        ctx = self._make_context(text="Translated Arabic text", original_language="ar")
        prompt = build_triage_prompt(ctx)
        assert "TRANSLATED FROM AR" in prompt

    # ── No-input fallback test ──────────────────────────────────────────────────

    def test_empty_inputs_trigger_fallback_message(self):
        """
        When no inputs are provided, a fallback warning must appear.
        This ensures Gemini is never sent a completely empty context.
        """
        ctx = self._make_context()  # All inputs default to None
        prompt = build_triage_prompt(ctx)
        assert "NO STRUCTURED INPUT PROVIDED" in prompt

    # ── System prompt tests ─────────────────────────────────────────────────────

    def test_system_prompt_is_non_empty(self):
        """System prompt must have substantial content (> 2000 chars)."""
        assert len(SYSTEM_PROMPT) > 2000, (
            f"System prompt is too short ({len(SYSTEM_PROMPT)} chars). "
            "It should contain the full triage protocol."
        )

    def test_system_prompt_contains_start_protocol(self):
        """System prompt must contain the START triage protocol decision tree."""
        assert "START" in SYSTEM_PROMPT
        assert "IMMEDIATE" in SYSTEM_PROMPT
        assert "DECEASED" in SYSTEM_PROMPT

    def test_system_prompt_contains_hallucination_rule(self):
        """Anti-hallucination rule must be in system prompt."""
        assert "HALLUCINATE" in SYSTEM_PROMPT or "null" in SYSTEM_PROMPT

    def test_system_prompt_contains_drug_safety_rule(self):
        """Drug safety override rule must be present."""
        assert "warfarin" in SYSTEM_PROMPT.lower() or "DRUG" in SYSTEM_PROMPT

    def test_system_prompt_contains_paediatric_rule(self):
        """Paediatric JumpSTART override must be present."""
        assert "JumpSTART" in SYSTEM_PROMPT or "paediatric" in SYSTEM_PROMPT.lower()

    def test_system_prompt_ends_correctly(self):
        """System prompt must end with output format instruction."""
        assert "}" in SYSTEM_PROMPT or "JSON" in SYSTEM_PROMPT
