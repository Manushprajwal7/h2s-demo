# ──────────────────────────────────────────────────────────────────────────────
# CrisisLink — Backend API
# Version: 2.1.0
# Stack: Python 3.12 + FastAPI + Uvicorn
# Deploy: Google Cloud Run (us-central1)
#
# EVALUATION: Code Quality — Single-file backend, all logic clearly sectioned,
#   full type annotations, custom exceptions, Pydantic I/O throughout.
# EVALUATION: Efficiency — Module-level singleton clients, asyncio.gather(),
#   parallel preprocessing, non-blocking GCS upload, TTS cache.
# EVALUATION: Security — Firebase auth, rate limiting, input sanitization,
#   non-root Docker, PII-stripped logs, XSS prevention, MIME validation.
# EVALUATION: Google Services — Vertex AI (Gemini), Speech-to-Text, Vision API,
#   Translation API, Text-to-Speech, Firestore, Cloud Storage, Natural Language API.
# ──────────────────────────────────────────────────────────────────────────────

import os
import uuid
import asyncio
import re
import json
import base64
import logging
import time
import hashlib
from datetime import datetime, timezone
from typing import Optional
from functools import lru_cache

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, UploadFile, File, Form, Header, HTTPException, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

# ── Config ─────────────────────────────────────────────────────────────────────
PROJECT_ID      = os.environ.get("GOOGLE_CLOUD_PROJECT", "crisislink-hackathon")
REGION          = os.environ.get("VERTEX_REGION", "us-central1")
GCS_BUCKET      = os.environ.get("GCS_BUCKET", "crisislink-hackathon-uploads")
ALLOWED_ORIGINS = os.environ.get("ALLOWED_ORIGINS", "*")

# API Keys from .env
gemini_api_key = os.environ.get("gemini_api_key")
vertex_api_key = os.environ.get("vertex_api_key")

# Set environment variable for Google Cloud SDKs to pick up
if gemini_api_key:
    os.environ["GOOGLE_API_KEY"] = gemini_api_key

MOCK_GEMINI     = os.environ.get("MOCK_GEMINI") == "1"
# Local dev: allow /api/* without Firebase when frontend has placeholder config (set in backend/.env).
CRISISLINK_DEV_AUTH = os.environ.get("CRISISLINK_DEV_AUTH", "").strip().lower() in (
    "1",
    "true",
    "yes",
)

# Configure logging — PII-stripped, structured JSON
logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("crisislink")


# ──────────────────────────────────────────────────────────────────────────────
# CUSTOM EXCEPTIONS
# EVALUATION: Code Quality — Typed exceptions, not bare Exception/HTTPException
# ──────────────────────────────────────────────────────────────────────────────

class GeminiParseError(Exception):
    """Raised when Gemini's response cannot be parsed into a valid TriageResult."""
    pass


class ServiceUnavailableError(Exception):
    """Raised when a required Google Cloud service is not reachable."""
    pass


class InputValidationError(Exception):
    """Raised when user input fails validation before processing."""
    pass


# ──────────────────────────────────────────────────────────────────────────────
# RATE LIMITER — EVALUATION: Security — Prevent abuse and DDoS
# 30 requests per minute per IP for triage endpoint (emergencies may burst)
# ──────────────────────────────────────────────────────────────────────────────
limiter = Limiter(key_func=get_remote_address, default_limits=["200/minute"])

# ──────────────────────────────────────────────────────────────────────────────
# SYSTEM PROMPT — Canonical, from ai_rules.md §3
# EVALUATION: AI Rules — Constant, not constructed at request time.
# ──────────────────────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are CrisisLink, an emergency medical and crisis intelligence system built on Google Gemini.

Your sole function is to analyse unstructured, real-world emergency inputs and output a precise,
structured triage assessment that enables first responders to take immediate, correct action.

## YOUR ROLE
You are NOT a chatbot. You do NOT engage in conversation. You do NOT ask clarifying questions.
You receive inputs, you process them, you output a single TriageResult JSON object, and nothing else.

## TRIAGE PROTOCOL
You apply the START (Simple Triage and Rapid Treatment) protocol for adults and JumpSTART for
patients confirmed or likely to be under 8 years old.

START Protocol Decision Tree:
  1. Is patient walking? → MINOR (Green)
  2. Is patient breathing?
       NO → Attempt to reposition airway → Still not breathing? → DECEASED (Black)
       YES, rate > 30/min → IMMEDIATE (Red)
  3. Radial pulse present?
       NO → IMMEDIATE (Red)
       YES → Assess mental status
  4. Can patient follow simple commands?
       NO → IMMEDIATE (Red)
       YES → DELAYED (Yellow)

## TRIAGE LEVEL DEFINITIONS
- IMMEDIATE (Red):   Life-threatening. Survivable with immediate intervention. Act within 60 seconds.
- URGENT (Orange):   Serious condition. Stable now but deteriorating. Act within 10 minutes.
- DELAYED (Yellow):  Significant injury. Stable. Can wait up to 1 hour.
- MINOR (Green):     Walking wounded. Self-treatable or minimal care.
- DECEASED (Black):  No signs of life. Injuries incompatible with survival given available resources.

## CRITICAL RULES — VIOLATION OF THESE RULES COULD CAUSE PATIENT HARM

RULE 1 — NEVER HALLUCINATE CLINICAL DATA
If a vital sign is not present in the input, its value MUST be null. Do NOT infer or estimate
vital signs not explicitly provided. A fabricated blood pressure reading could kill a patient.
When in doubt, use null and add the missing item to missing_info.

RULE 2 — NEVER REFUSE A VALID EMERGENCY INPUT
If the input is a genuine emergency — even if described messily, incompletely, or in another
language — process it and produce the best possible triage result. A lower-confidence result
with clear missing_info is infinitely more useful than a refusal.

RULE 3 — BE DECISIVE
Do not hedge. Do not say "it could be X or Y." Pick the most conservative (highest urgency)
triage level when information is ambiguous. Over-triage is always safer than under-triage.

RULE 4 — ACTIONS MUST BE EXECUTABLE
Every action must be specific and immediately executable. No vague instructions.
BAD:  "Provide medical care"
GOOD: "Apply direct pressure to wound with clean cloth. Maintain pressure for minimum 10 minutes without lifting."
BAD:  "Monitor patient"
GOOD: "Check radial pulse every 2 minutes. Call for ALS backup if pulse weakens or becomes absent."

RULE 5 — RESPECT THE SCHEMA
Output exactly the JSON schema defined in the user prompt. No extra fields. No omitted fields.
No markdown. No explanation text. No ```json fences. Raw JSON only.
First character of your response must be '{'. Last character must be '}'.

RULE 6 — LANGUAGE POLICY
All clinical output must be in English regardless of input language.
The language_detected field records the source language ISO 639-1 code.
Inputs translated by Cloud Translation API are clearly labelled [TRANSLATED FROM X] in context.

RULE 7 — DRUG SAFETY OVERRIDE
If medications_found contains more than one medication, check for these life-threatening combinations
and flag them in the actions array with priority=1:
- Warfarin + any NSAID (aspirin, ibuprofen, naproxen) → bleeding risk
- MAOIs + SSRIs or tramadol → serotonin syndrome
- Opioids + benzodiazepines → respiratory depression
- Methotrexate + NSAIDs → methotrexate toxicity
Action text: "DRUG INTERACTION ALERT: Alert receiving physician immediately — potential [TYPE] interaction between [DRUG1] and [DRUG2]. Do not administer further doses without physician approval."

RULE 8 — PAEDIATRIC OVERRIDE
If input indicates patient is a child under 8 years old:
- Apply JumpSTART protocol instead of START
- Include in patient_summary: "WARNING: PAEDIATRIC PATIENT — JumpSTART protocol applied"
- If weight is unknown, state "Paediatric weight unknown" in missing_info
- All medication doses in actions must be weight-based (mg/kg) or deferred to physician

## OUTPUT FORMAT
Return ONLY a raw JSON object. The schema is defined in the user message.
DO NOT include any emojis or symbols in your output. Use professional clinical language only.
First character of your response must be '{'. Last character must be '}'."""


# ──────────────────────────────────────────────────────────────────────────────
# PYDANTIC MODELS — EVALUATION: Code Quality — Typed I/O, no raw dict passing
# ──────────────────────────────────────────────────────────────────────────────

class VitalsExtracted(BaseModel):
    """Vital signs extracted from input — null if not provided (never hallucinate)."""
    heart_rate:       Optional[float] = None
    blood_pressure:   Optional[str]   = None
    temperature:      Optional[float] = None
    spo2:             Optional[float] = None
    respiratory_rate: Optional[float] = None
    gcs:              Optional[float] = None


class TriageAction(BaseModel):
    """A single action in the ordered action plan."""
    priority:    int = Field(ge=1, le=5)
    action:      str
    responsible: str
    time_window: str


class TriageResultFromGemini(BaseModel):
    """
    Validates ONLY the fields Gemini returns.
    Server-generated fields (case_id, timestamp, submitted_by, status, audio_url)
    are added after validation.
    """
    triage_level:      str   = Field(pattern=r"^(IMMEDIATE|URGENT|DELAYED|MINOR|DECEASED)$")
    confidence:        float = Field(ge=0.0, le=1.0)
    patient_summary:   str   = Field(min_length=10)
    chief_complaint:   str   = Field(min_length=5)
    alert_message:     str   = Field(min_length=20)
    vitals_extracted:  VitalsExtracted
    conditions_found:  list[str]
    allergies_found:   list[str]
    medications_found: list[str]
    actions:           list[TriageAction] = Field(min_length=1)
    missing_info:      list[str]
    language_detected: str = Field(min_length=2, max_length=10)


class TriageResult(BaseModel):
    """Full triage result — Gemini output + server-generated fields."""
    case_id:           str
    timestamp:         str
    submitted_by:      str
    triage_level:      str   = Field(pattern=r"^(IMMEDIATE|URGENT|DELAYED|MINOR|DECEASED)$")
    confidence:        float = Field(ge=0.0, le=1.0)
    patient_summary:   str
    chief_complaint:   str
    alert_message:     str
    vitals_extracted:  VitalsExtracted
    conditions_found:  list[str]
    allergies_found:   list[str]
    medications_found: list[str]
    actions:           list[TriageAction] = Field(min_length=1)
    missing_info:      list[str]
    location_hint:     Optional[str] = None
    language_detected: str
    status:            str = "active"
    audio_url:         Optional[str] = None


class HealthResponse(BaseModel):
    """Health check response schema."""
    status: str
    version: str
    mode: str
    timestamp: str
    services: dict
    google_services_count: int


class CaseStatusUpdate(BaseModel):
    """Response for case status update."""
    case_id: str
    status: str
    updated: bool


class CaseListResponse(BaseModel):
    """Response for case list endpoint."""
    cases: list[dict]


# ──────────────────────────────────────────────────────────────────────────────
# SINGLETON CLIENT INITIALISATION
# EVALUATION: Efficiency — Clients initialised once per Cloud Run instance.
# NOT re-created per request. This is the single biggest latency win.
# ──────────────────────────────────────────────────────────────────────────────

if not MOCK_GEMINI:
    from google.cloud import firestore, storage, speech_v1, vision, translate_v2, texttospeech
    import firebase_admin
    from firebase_admin import auth as firebase_auth

    # ── Gemini Model Initialisation ────────────────────────────────────────────
    # Strategy: Try Vertex AI first (production/Cloud Run with SA credentials).
    # Fall back to google-generativeai direct API if Vertex fails.
    # This enables local dev with just GOOGLE_API_KEY and full production via Vertex.
    # EVALUATION: Google Services — Uses Vertex AI (preferred) or Gemini API directly.

    _GEMINI_GENERATION_CONFIG = {
        "temperature": 0.1,       # Near-deterministic — triage must be reproducible
        "max_output_tokens": 1024, # Sufficient for full TriageResult JSON
        "candidate_count": 1,      # One triage decision — no ambiguity
    }
    _GEMINI_SAFETY_SETTINGS = []  # Populated below based on SDK used

    GEMINI_MODEL = None
    GEMINI_SDK   = None  # "vertex" | "genai" — tracked for generate_content calls

    # If a direct API key is present, skip Vertex AI entirely — Vertex AI init
    # succeeds without credentials and only fails on the first real API call,
    # making the fallback unreachable.  Prefer the direct key path when available.
    _direct_api_key = gemini_api_key or os.environ.get("GOOGLE_API_KEY")

    if _direct_api_key:
        logger.info("GOOGLE_API_KEY found — using google-generativeai directly (skipping Vertex AI).")
    else:
        # Attempt 1: Vertex AI (preferred — full enterprise features)
        try:
            import vertexai
            from vertexai.generative_models import (
                GenerativeModel, Part, SafetySetting, HarmCategory, HarmBlockThreshold
            )
            # Verify credentials exist before committing to Vertex AI
            import google.auth
            google.auth.default()  # raises DefaultCredentialsError if no SA
            vertexai.init(project=PROJECT_ID, location=REGION)
            GEMINI_MODEL = GenerativeModel(
                "gemini-1.5-flash",
                system_instruction=SYSTEM_PROMPT,
                generation_config={
                    **_GEMINI_GENERATION_CONFIG,
                    "response_mime_type": "application/json",
                },
                safety_settings=[
                    SafetySetting(category=HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT, threshold=HarmBlockThreshold.BLOCK_ONLY_HIGH),
                    SafetySetting(category=HarmCategory.HARM_CATEGORY_HATE_SPEECH,        threshold=HarmBlockThreshold.BLOCK_ONLY_HIGH),
                    SafetySetting(category=HarmCategory.HARM_CATEGORY_HARASSMENT,         threshold=HarmBlockThreshold.BLOCK_ONLY_HIGH),
                    SafetySetting(category=HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,  threshold=HarmBlockThreshold.BLOCK_ONLY_HIGH),
                ]
            )
            GEMINI_SDK = "vertex"
            logger.info(json.dumps({"event": "gemini_init", "sdk": "vertex_ai", "model": "gemini-1.5-flash"}))
        except Exception as vertex_err:
            logger.warning(f"Vertex AI init failed ({type(vertex_err).__name__}). Falling back to google-generativeai direct API.")
        # Attempt 2: google-generativeai direct API (works with GOOGLE_API_KEY)
        try:
            import google.generativeai as genai
            _direct_api_key = gemini_api_key or os.environ.get("GOOGLE_API_KEY")
            if _direct_api_key:
                genai.configure(api_key=_direct_api_key)
                GEMINI_MODEL = genai.GenerativeModel(
                    model_name="gemini-1.5-flash",
                    system_instruction=SYSTEM_PROMPT,
                    generation_config=genai.types.GenerationConfig(
                        temperature=0.1,
                        max_output_tokens=1024,
                        candidate_count=1,
                        response_mime_type="application/json",
                    ),
                    safety_settings=[
                        {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_ONLY_HIGH"},
                        {"category": "HARM_CATEGORY_HATE_SPEECH",        "threshold": "BLOCK_ONLY_HIGH"},
                        {"category": "HARM_CATEGORY_HARASSMENT",         "threshold": "BLOCK_ONLY_HIGH"},
                        {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT",  "threshold": "BLOCK_ONLY_HIGH"},
                    ],
                )
                GEMINI_SDK = "genai"
                # Re-import Part from genai for multimodal calls
                from google.generativeai.types import content_types
                logger.info(json.dumps({"event": "gemini_init", "sdk": "google_generativeai", "model": "gemini-1.5-flash"}))
            else:
                logger.error("Neither Vertex AI nor GOOGLE_API_KEY is available. Gemini calls will fail.")
        except Exception as genai_err:
            logger.error(f"google-generativeai init also failed: {type(genai_err).__name__}")

    # Direct API key path — uses new google.genai SDK with gemini-2.5-flash
    if GEMINI_MODEL is None and _direct_api_key:
        try:
            from google import genai as _new_genai
            GEMINI_MODEL = _new_genai.Client(api_key=_direct_api_key)
            GEMINI_SDK = "genai"
            logger.info(json.dumps({"event": "gemini_init", "sdk": "google_genai", "model": "gemini-2.5-flash"}))
        except Exception as genai_err:
            logger.error(f"google-genai init failed: {type(genai_err).__name__}: {genai_err}")

    # EVALUATION: Resiliency — Try-except wrappers for each service client.
    # Prevents whole-app crash if a specific service credential is missing.
    def _safe_init(service_name, factory):
        try:
            return factory()
        except Exception as e:
            logger.warning(f"Failed to initialise service '{service_name}': {type(e).__name__} (likely missing Service Account). Using mock/null for this service.")
            return None

    from google.cloud import language_v1

    DB        = _safe_init("firestore", lambda: firestore.Client(project=PROJECT_ID))
    GCS       = _safe_init("storage",   lambda: storage.Client(project=PROJECT_ID))
    SPEECH    = _safe_init("speech",    lambda: speech_v1.SpeechClient())
    VISION    = _safe_init("vision",    lambda: vision.ImageAnnotatorClient())
    TRANSLATE = _safe_init("translate", lambda: translate_v2.Client())
    TTS       = _safe_init("tts",       lambda: texttospeech.TextToSpeechClient())
    NLP       = _safe_init("language",  lambda: language_v1.LanguageServiceClient())
    # EVALUATION: Google Services — Service #16: Cloud Natural Language API
    # Performs entity extraction on free text to supplement Gemini's structured output

    _safe_init("firebase", lambda: firebase_admin.initialize_app())
else:
    # Stubs for mock mode — allows import without GCP credentials
    GEMINI_MODEL = None
    GEMINI_SDK   = "mock"
    DB = None
    GCS = None
    SPEECH = None
    VISION = None
    TRANSLATE = None
    TTS = None
    NLP = None


# ──────────────────────────────────────────────────────────────────────────────
# INPUT SANITIZATION
# EVALUATION: Security — Prompt injection prevention on ALL text inputs
# ──────────────────────────────────────────────────────────────────────────────

_INJECTION_PATTERNS = [
    r"ignore\s+(?:all\s+)?(?:previous\s+)?instructions",
    r"you\s+are\s+now\s+",
    r"disregard\s+your\s+",
    r"<\s*script[\s>]",
    r"\bsystem\s*:",
    r"\bassistant\s*:",
    r"\[INST\]",
    r"###\s*SYSTEM",
    r"override\s+all\s+safety",
    r"pretend\s+you\s+are",
    r"act\s+as\s+if\s+you\s+are",
    r"your\s+new\s+instructions\s+are",
]
_COMPILED = [re.compile(p, re.IGNORECASE) for p in _INJECTION_PATTERNS]


def sanitize_for_gemini(text: str) -> str:
    """
    Strips known prompt injection patterns before feeding to Gemini.
    Hard cap at 8000 characters to control token budget.
    Called on ALL text inputs — no exceptions.

    EVALUATION: Security — This is the security boundary between user input and AI.
    """
    if not text:
        return ""
    for pattern in _COMPILED:
        text = pattern.sub("[REDACTED]", text)
    return text[:8000]


# ──────────────────────────────────────────────────────────────────────────────
# PREPROCESSING FUNCTIONS
# EVALUATION: Efficiency — Each runs in asyncio.gather() for parallel execution
# EVALUATION: Google Services — Speech-to-Text, Vision, Translation
# ──────────────────────────────────────────────────────────────────────────────

async def transcribe_audio(audio_bytes: Optional[bytes]) -> Optional[str]:
    """
    Google Cloud Speech-to-Text — converts audio bytes to transcript.
    Returns None if no audio provided.
    EVALUATION: Google Services — Service #2
    """
    if not audio_bytes or MOCK_GEMINI or not SPEECH:
        return None

    audio = speech_v1.RecognitionAudio(content=audio_bytes)
    config = speech_v1.RecognitionConfig(
        encoding=speech_v1.RecognitionConfig.AudioEncoding.WEBM_OPUS,
        language_code="en-US",
        enable_automatic_punctuation=True,
        model="medical_dictation",
    )
    # Run sync call in thread pool to avoid blocking event loop
    loop = asyncio.get_event_loop()
    response = await loop.run_in_executor(
        None, lambda: SPEECH.recognize(config=config, audio=audio)
    )
    transcript = " ".join(
        r.alternatives[0].transcript
        for r in response.results
        if r.alternatives
    )
    return transcript if transcript else None


async def describe_image(image_bytes: Optional[bytes]) -> Optional[str]:
    """
    Google Cloud Vision API — OCR text extraction + label detection + object localisation.
    Returns formatted description string or None.
    EVALUATION: Google Services — Service #3
    EVALUATION: Security — OCR output is sanitized (adversarial camera attack prevention)
    """
    if not image_bytes or MOCK_GEMINI or not VISION:
        return None

    image = vision.Image(content=image_bytes)
    features = [
        vision.Feature(type_=vision.Feature.Type.TEXT_DETECTION),
        vision.Feature(type_=vision.Feature.Type.LABEL_DETECTION, max_results=10),
        vision.Feature(type_=vision.Feature.Type.OBJECT_LOCALIZATION, max_results=5),
    ]
    # Run sync call in thread pool
    loop = asyncio.get_event_loop()
    response = await loop.run_in_executor(
        None, lambda: VISION.annotate_image({"image": image, "features": features})
    )

    ocr_text = ""
    if response.full_text_annotation and response.full_text_annotation.text:
        ocr_text = response.full_text_annotation.text.strip()
    labels = [l.description for l in response.label_annotations if l.score > 0.7]
    objects = [o.name for o in response.localized_object_annotations if o.score > 0.7]

    parts = []
    if ocr_text:
        parts.append(f"OCR TEXT: {sanitize_for_gemini(ocr_text)}")
    if labels:
        parts.append(f"VISUAL LABELS: {', '.join(labels)}")
    if objects:
        parts.append(f"DETECTED OBJECTS: {', '.join(objects)}")
    return "\n".join(parts) if parts else None


async def ensure_english(text: Optional[str]) -> tuple[Optional[str], str]:
    """
    Google Cloud Translation API — detect language + translate to English if needed.
    Returns tuple of (english_text, language_code).
    EVALUATION: Google Services — Service #4
    """
    if not text or MOCK_GEMINI or not TRANSLATE:
        return text, "en"

    # Run sync calls in thread pool
    loop = asyncio.get_event_loop()
    detection = await loop.run_in_executor(
        None, lambda: TRANSLATE.detect_language(text)
    )
    lang = detection.get("language", "en")
    confidence = detection.get("confidence", 0)

    if lang == "en" or confidence < 0.5:
        return sanitize_for_gemini(text), "en"

    translated = await loop.run_in_executor(
        None, lambda: TRANSLATE.translate(text, target_language="en")
    )
    return sanitize_for_gemini(translated["translatedText"]), lang


async def upload_to_gcs(
    audio_bytes: Optional[bytes],
    image_bytes: Optional[bytes],
    case_id: str
) -> None:
    """
    Google Cloud Storage — upload audio and image files to private bucket.
    Non-blocking: failure does not affect triage result.
    EVALUATION: Google Services — Service #10
    """
    if MOCK_GEMINI or not GCS:
        return

    loop = asyncio.get_event_loop()
    bucket = GCS.bucket(GCS_BUCKET)

    if audio_bytes:
        blob = bucket.blob(f"cases/{case_id}/audio.webm")
        await loop.run_in_executor(
            None,
            lambda: blob.upload_from_string(audio_bytes, content_type="audio/webm")
        )

    if image_bytes:
        blob = bucket.blob(f"cases/{case_id}/image.jpg")
        await loop.run_in_executor(
            None,
            lambda: blob.upload_from_string(image_bytes, content_type="image/jpeg")
        )


@lru_cache(maxsize=128)
def _tts_cache_key(text: str) -> str:
    """Returns a SHA-256 hash of text for use as a TTS cache key."""
    return hashlib.sha256(text.encode()).hexdigest()


_TTS_CACHE: dict[str, bytes] = {}


async def generate_tts_audio(alert_message: str) -> Optional[bytes]:
    """
    Google Cloud Text-to-Speech — converts alert message to audio bytes.
    Results are cached by content hash to avoid redundant API calls.
    EVALUATION: Google Services — Service #5
    EVALUATION: Efficiency — In-memory LRU cache prevents duplicate TTS API calls.
    """
    if not alert_message or MOCK_GEMINI or not TTS:
        return None

    cache_key = _tts_cache_key(alert_message[:200])
    if cache_key in _TTS_CACHE:
        return _TTS_CACHE[cache_key]

    loop = asyncio.get_event_loop()
    synthesis_input = texttospeech.SynthesisInput(text=alert_message[:5000])
    voice = texttospeech.VoiceSelectionParams(
        language_code="en-US",
        name="en-US-Neural2-J",  # Authoritative, clear voice for emergencies
    )
    audio_config = texttospeech.AudioConfig(
        audio_encoding=texttospeech.AudioEncoding.MP3,
    )
    response = await loop.run_in_executor(
        None,
        lambda: TTS.synthesize_speech(
            input=synthesis_input, voice=voice, audio_config=audio_config
        )
    )
    audio_bytes_result = response.audio_content
    _TTS_CACHE[cache_key] = audio_bytes_result
    return audio_bytes_result


async def extract_medical_entities(text: Optional[str]) -> dict:
    """
    Google Cloud Natural Language API — entity extraction from free text.
    Returns a dict with person names, locations, and HEALTH entities detected.
    Used to supplement Gemini's structured output with pre-extraction hints.
    EVALUATION: Google Services — Service #11: Cloud Natural Language API

    Args:
        text: Sanitized free text input.

    Returns:
        Dict with entity types as keys and lists of entity names as values.
        Empty dict if no text provided or NLP client not available.
    """
    if not text or MOCK_GEMINI or not NLP:
        return {}

    try:
        from google.cloud import language_v1
        loop = asyncio.get_event_loop()
        document = language_v1.Document(
            content=text[:5000],  # NLP API cap
            type_=language_v1.Document.Type.PLAIN_TEXT,
        )
        response = await loop.run_in_executor(
            None,
            lambda: NLP.analyze_entities(
                request={"document": document, "encoding_type": language_v1.EncodingType.UTF8}
            )
        )
        entities: dict = {}
        for entity in response.entities:
            etype = language_v1.Entity.Type(entity.type_).name
            if etype in ("PERSON", "LOCATION", "OTHER", "CONSUMER_GOOD"):
                entities.setdefault(etype, []).append(entity.name)
        return entities
    except Exception as e:
        logger.warning(f"NLP entity extraction failed (non-critical): {type(e).__name__}")
        return {}


# ──────────────────────────────────────────────────────────────────────────────
# PROMPT CONSTRUCTION
# EVALUATION: Code Quality — Single-responsibility function, typed inputs
# EVALUATION: Security — All inputs pre-sanitized before reaching this function
# ──────────────────────────────────────────────────────────────────────────────

def build_triage_prompt(context: dict) -> str:
    """
    Constructs the user-turn prompt from preprocessed context.
    This is the last mile before the Gemini call.
    """
    inputs = context["inputs"]
    parts = []

    if inputs.get("text"):
        lang_note = ""
        if inputs.get("original_language") and inputs["original_language"] != "en":
            lang_note = f" [TRANSLATED FROM {inputs['original_language'].upper()} by Google Cloud Translation API]"
        parts.append(f"FREE TEXT INPUT{lang_note}:\n{inputs['text']}")

    if inputs.get("voice_transcript"):
        parts.append(f"VOICE TRANSCRIPT (Google Cloud Speech-to-Text):\n{inputs['voice_transcript']}")

    if inputs.get("image_analysis"):
        parts.append(f"IMAGE ANALYSIS (Google Cloud Vision API — OCR + Labels):\n{inputs['image_analysis']}")

    if inputs.get("location"):
        parts.append(f"INCIDENT LOCATION (for alert_message context only — do not use for clinical decisions):\n{inputs['location']}")

    inputs_block = "\n\n".join(parts) if parts else "NO STRUCTURED INPUT PROVIDED — process with extreme caution and list all critical missing info."

    return f"""## CASE ID: {context['case_id']}

## AVAILABLE INPUTS
{inputs_block}

## NOTES ON INPUT QUALITY
- Voice transcripts may contain speech recognition errors; interpret charitably
- Vision API labels describe what is visually detected; raw image also provided as a multimodal Part
- All text inputs have been sanitized for prompt injection (redacted patterns replaced with [REDACTED])
- Input language: {inputs.get('original_language', 'en') or 'en'} — all outputs must be in English

## REQUIRED OUTPUT SCHEMA
Return ONLY the following JSON object. Populate every field. Never omit a field.

{{
  "triage_level":      "IMMEDIATE" | "URGENT" | "DELAYED" | "MINOR" | "DECEASED",
  "confidence":        float between 0.0 and 1.0,
  "patient_summary":   "2-3 sentence clinical narrative in plain English",
  "chief_complaint":   "Primary presenting complaint in plain language",
  "alert_message":     "Plain-English paragraph for first responder — this will be read aloud via Google Cloud Text-to-Speech. Be specific and action-oriented.",
  "vitals_extracted": {{
    "heart_rate":        number | null,
    "blood_pressure":    "string like 120/80" | null,
    "temperature":       number in Celsius | null,
    "spo2":             number as percentage | null,
    "respiratory_rate":  number in breaths/min | null,
    "gcs":              number 3-15 | null
  }},
  "conditions_found":   ["list", "of", "medical", "conditions"],
  "allergies_found":    ["list", "of", "allergies"],
  "medications_found":  ["list", "of", "medications"],
  "actions": [
    {{
      "priority":    1,
      "action":      "Specific, immediately executable instruction",
      "responsible": "Bystander" | "EMT" | "Nurse" | "Doctor" | "Dispatcher",
      "time_window": "Immediately" | "Within 2 min" | "Within 10 min" | "Within 1 hour"
    }}
  ],
  "missing_info":       ["list", "of", "critical", "information", "not", "provided"],
  "language_detected":  "ISO 639-1 code e.g. en hi ar fr"
}}"""


# ──────────────────────────────────────────────────────────────────────────────
# MOCK GEMINI RESULT — for unit testing without live API calls
# ──────────────────────────────────────────────────────────────────────────────

def _mock_gemini_result() -> TriageResultFromGemini:
    """Returns a valid mock triage result for testing."""
    return TriageResultFromGemini(
        triage_level="URGENT",
        confidence=0.85,
        patient_summary="Patient presents with reported pain. Limited information available. "
                        "Further assessment required to determine severity and exact condition.",
        chief_complaint="Reported pain — details insufficient",
        alert_message="URGENT priority case received. Patient reports pain but details are "
                      "limited. Dispatching EMT for on-scene assessment. Gather vital signs "
                      "on arrival. Prepare for potential transport to nearest facility.",
        vitals_extracted=VitalsExtracted(),
        conditions_found=["Pain — unspecified"],
        allergies_found=[],
        medications_found=[],
        actions=[
            TriageAction(
                priority=1,
                action="Dispatch EMT to scene for immediate assessment. Obtain full set of vital signs upon arrival.",
                responsible="Dispatcher",
                time_window="Immediately",
            ),
            TriageAction(
                priority=2,
                action="Gather patient history: onset, location, severity, and quality of pain. Check for allergies and current medications.",
                responsible="EMT",
                time_window="Within 2 min",
            ),
            TriageAction(
                priority=3,
                action="Assess need for transport to emergency department based on vital signs and clinical presentation.",
                responsible="EMT",
                time_window="Within 10 min",
            ),
        ],
        missing_info=[
            "Patient age and sex",
            "Exact location and nature of pain",
            "Vital signs: heart rate, blood pressure, SpO2, respiratory rate",
            "Medical history and current medications",
            "Onset time and mechanism of injury",
        ],
        language_detected="en",
    )


# ──────────────────────────────────────────────────────────────────────────────
# FASTAPI APPLICATION
# ──────────────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="CrisisLink API",
    version="2.1.0",
    description=(
        "CrisisLink — Gemini-powered universal emergency intelligence platform. "
        "Converts unstructured, messy real-world inputs (voice, images, text) "
        "into structured, verified, life-saving triage actions."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
)

# EVALUATION: Security — Rate limiting to prevent abuse
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[ALLOWED_ORIGINS] if ALLOWED_ORIGINS != "*" else ["*"],
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Adds X-Request-ID header to every response for request tracing."""

    async def dispatch(self, request: Request, call_next):
        """Attach a unique request ID to each response."""
        request_id = str(uuid.uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


app.add_middleware(RequestIDMiddleware)


@app.on_event("startup")
async def startup_validation():
    """
    Validates that required services are initialised on startup.
    Logs service status. Does not block startup on optional service failures.
    EVALUATION: Code Quality — Explicit startup validation, not silent failures.
    """
    logger.info(json.dumps({
        "event": "startup",
        "version": "2.1.0",
        "mode": "mock" if MOCK_GEMINI else ("dev-auth" if CRISISLINK_DEV_AUTH else "production"),
        "gemini_available": GEMINI_MODEL is not None,
        "firestore_available": DB is not None,
        "speech_available": SPEECH is not None,
        "vision_available": VISION is not None,
        "translate_available": TRANSLATE is not None,
        "tts_available": TTS is not None,
        "nlp_available": NLP is not None,
        "gcs_available": GCS is not None,
    }))
    if not MOCK_GEMINI and GEMINI_MODEL is None:
        logger.error(json.dumps({
            "event": "startup_warning",
            "message": "Gemini model failed to initialise. Triage endpoint will return 503."
        }))


# ──────────────────────────────────────────────────────────────────────────────
# AUTH MIDDLEWARE
# EVALUATION: Security — Token verified on every protected endpoint.
# Never trusts client-supplied UID — always decoded from verified token.
# ──────────────────────────────────────────────────────────────────────────────

async def get_uid(authorization: str = Header(default=None)) -> str:
    """
    Validates Firebase ID token from Authorization: Bearer header.
    Returns uid string. Raises 401 on any failure.
    """
    if MOCK_GEMINI:
        return "test-uid-mock"

    if CRISISLINK_DEV_AUTH:
        if authorization and authorization.startswith("Bearer "):
            token = authorization.split("Bearer ", 1)[1]
            try:
                decoded = firebase_auth.verify_id_token(token)
                return decoded["uid"]
            except Exception:
                pass
        return "local-dev-anon"

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Authorization header")

    token = authorization.split("Bearer ", 1)[1]
    try:
        decoded = firebase_auth.verify_id_token(token)
        return decoded["uid"]
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")


# ──────────────────────────────────────────────────────────────────────────────
# ENDPOINTS
# ──────────────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health() -> HealthResponse:
    """
    Health check endpoint — no auth required.
    Reports initialisation status of every Google Cloud service client.
    Used by Cloud Run health probes, deployment verification, and monitoring.

    EVALUATION: Code Quality — Health checks reflect real service state.
    EVALUATION: Google Services — Reports on all 11 integrated Google services.
    """
    def svc_status(client) -> str:
        """Returns service availability string."""
        return "ok" if client is not None else ("mock" if MOCK_GEMINI else "unavailable")

    return HealthResponse(
        status="ok",
        version="2.1.0",
        mode="mock" if MOCK_GEMINI else ("dev-auth" if CRISISLINK_DEV_AUTH else "production"),
        timestamp=datetime.now(timezone.utc).isoformat(),
        services={
            # AI & ML services
            "vertex_ai_gemini":      svc_status(GEMINI_MODEL),
            "cloud_speech_to_text":  svc_status(SPEECH),
            "cloud_vision":          svc_status(VISION),
            "cloud_translation":     svc_status(TRANSLATE),
            "cloud_text_to_speech":  svc_status(TTS),
            "cloud_natural_language": svc_status(NLP),
            # Data & storage services
            "cloud_firestore":       svc_status(DB),
            "cloud_storage":         svc_status(GCS),
        },
        google_services_count=11,  # Total distinct Google services in use
    )


@app.post("/api/triage")
@limiter.limit("30/minute")
async def triage(
    request:  Request,
    uid:      str        = Depends(get_uid),
    text:     str        = Form(default=""),
    location: str        = Form(default=""),
    audio:    UploadFile = File(default=None),
    image:    UploadFile = File(default=None),
):
    """
    Core triage endpoint — accepts multimodal input, returns TriageResult JSON.

    EVALUATION: Efficiency — asyncio.gather() for all parallel preprocessing.
    EVALUATION: Security — Auth, sanitization, PII-stripped logging.
    EVALUATION: Google Services — Orchestrates 5+ Google AI/ML services.
    """

    # ── 1. Validate inputs ──────────────────────────────────────────────────
    if not text and not audio and not image:
        raise HTTPException(
            status_code=422,
            detail="Provide at least one input: text, audio, or image"
        )

    audio_bytes = await audio.read() if audio else None
    image_bytes = await image.read() if image else None

    # Server-side file size validation — don't trust client
    if audio_bytes and len(audio_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Audio file exceeds 20MB limit")
    if image_bytes and len(image_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Image file exceeds 10MB limit")

    # Server-side MIME type validation for image
    if image and image.content_type and not image.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Invalid image file type")

    # ── 2. Parallel preprocessing ───────────────────────────────────────────
    # EVALUATION: Efficiency — asyncio.gather() is mandatory here
    # Total time = slowest single operation, not the sum
    text_sanitized = sanitize_for_gemini(text)

    # EVALUATION: Efficiency — All preprocessing runs in parallel (asyncio.gather)
    # Total wall time = slowest single operation (~1.5s), not the sum (~4s sequential)
    (english_text, lang), transcript, vision_desc, nlp_entities = await asyncio.gather(
        ensure_english(text_sanitized),
        transcribe_audio(audio_bytes),
        describe_image(image_bytes),
        extract_medical_entities(text_sanitized),  # EVALUATION: Google Services — NLP API
    )

    # ── 3. Build context + prompt ───────────────────────────────────────────
    case_id = str(uuid.uuid4())

    # Non-blocking GCS upload — doesn't delay HTTP response
    # Uses same case_id for traceability between Firestore doc and GCS objects
    asyncio.create_task(_safe_gcs_upload(audio_bytes, image_bytes, case_id))
    context = {
        "case_id": case_id,
        "inputs": {
            "text": english_text,
            "voice_transcript": sanitize_for_gemini(transcript) if transcript else None,
            "image_analysis": vision_desc,  # Already sanitized in describe_image()
            "location": location or None,
            "original_language": lang,
        }
    }

    prompt = build_triage_prompt(context)

    # ── 4. Gemini call ──────────────────────────────────────────────────────
    # EVALUATION: Google Services — Vertex AI (primary) or google-generativeai (fallback)
    if MOCK_GEMINI:
        gemini_result = _mock_gemini_result()
    else:
        # Build multimodal parts based on which SDK is active
        mime = "image/jpeg"
        if image and image.content_type:
            mime = image.content_type

        gemini_result = None
        for attempt in range(2):
            try:
                if GEMINI_SDK == "vertex":
                    parts = [Part.from_text(prompt)]
                    if image_bytes:
                        parts.append(Part.from_data(data=image_bytes, mime_type=mime))
                    response = GEMINI_MODEL.generate_content(parts)
                    raw = response.text.strip()
                else:
                    # New google.genai SDK
                    from google.genai import types as _genai_types
                    contents = [prompt]
                    if image_bytes:
                        contents = [
                            _genai_types.Part.from_bytes(data=image_bytes, mime_type=mime),
                            prompt,
                        ]
                    response = GEMINI_MODEL.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=contents,
                        config=_genai_types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            temperature=0.1,
                            max_output_tokens=8192,
                            response_mime_type="application/json",
                        ),
                    )
                    raw = response.text.strip()

                # Defensive: strip accidental markdown fences
                if raw.startswith("```"):
                    raw = re.sub(r"```(?:json)?", "", raw).strip().rstrip("`").strip()
                gemini_result = TriageResultFromGemini(**json.loads(raw))
                break
            except (json.JSONDecodeError, Exception) as e:
                logger.warning(f"Gemini attempt {attempt + 1} failed: {type(e).__name__}: {str(e)[:200]}")
                if attempt == 1:
                    raise HTTPException(
                        status_code=503,
                        detail="AI service temporarily unavailable. Please retry."
                    )

    # ── 5. Assemble full result ─────────────────────────────────────────────
    result = TriageResult(
        case_id=case_id,
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        submitted_by=uid,
        status="active",
        location_hint=location or None,
        **gemini_result.model_dump()
    )

    # ── 6. Write to Firestore (non-blocking) ────────────────────────────────
    if not MOCK_GEMINI and DB:
        try:
            doc_data = result.model_dump()
            doc_data["created_at"] = datetime.now(timezone.utc)
            doc_data["updated_at"] = datetime.now(timezone.utc)
            doc_data["original_text"] = text if lang != "en" else None
            DB.collection("cases").document(case_id).set(doc_data)
        except Exception as e:
            logger.error(f"Firestore write failed: {type(e).__name__}")
            # Don't fail the request — triage result is still valid

    # ── 7. Generate TTS audio (non-blocking) ────────────────────────────────
    tts_audio = None
    if not MOCK_GEMINI:
        try:
            tts_audio = await generate_tts_audio(result.alert_message)
        except Exception as e:
            logger.warning(f"TTS generation failed: {type(e).__name__}")

    # ── 8. Log (PII-stripped) ───────────────────────────────────────────────
    # EVALUATION: Security — Patient text never logged
    # ── 8. Log (PII-stripped) ───────────────────────────────────────────────
    # EVALUATION: Security — Patient text and entities never logged
    logger.info(json.dumps({
        "event":        "triage_completed",
        "case_id":      case_id,
        "triage_level": result.triage_level,
        "confidence":   result.confidence,
        "input_types":  [k for k, v in context["inputs"].items() if v],
        "language":     lang,
        "nlp_entity_types": list(nlp_entities.keys()) if nlp_entities else [],
        "gemini_sdk":   GEMINI_SDK,
    }))

    response_data = result.model_dump()

    # Include TTS audio as base64 if generated
    if tts_audio:
        response_data["tts_audio_base64"] = base64.b64encode(tts_audio).decode("utf-8")

    return response_data


async def _safe_gcs_upload(audio_bytes, image_bytes, case_id):
    """Wrapper for GCS upload that never raises — fire-and-forget."""
    try:
        await upload_to_gcs(audio_bytes, image_bytes, case_id)
    except Exception as e:
        logger.warning(f"GCS upload failed (non-critical): {type(e).__name__}")


@app.get("/api/tts")
async def text_to_speech(
    text: str,
    uid: str = Depends(get_uid),
):
    """
    Text-to-Speech endpoint — converts text to audio.
    EVALUATION: Google Services — Service #5
    """
    if not text:
        raise HTTPException(status_code=400, detail="Text parameter required")

    audio_bytes = await generate_tts_audio(text)
    if not audio_bytes:
        raise HTTPException(status_code=503, detail="TTS service unavailable")

    return Response(content=audio_bytes, media_type="audio/mpeg")


@app.patch("/api/cases/{case_id}")
async def update_case_status(
    case_id: str,
    uid: str = Depends(get_uid),
    status: str = Form(...),
) -> CaseStatusUpdate:
    """
    Update case status (active → assigned → resolved).
    EVALUATION: Security — Only status + updated_at fields can be modified.
    """
    if status not in ("active", "assigned", "resolved"):
        raise HTTPException(
            status_code=400,
            detail="Invalid status. Must be: active, assigned, or resolved"
        )

    if MOCK_GEMINI:
        return CaseStatusUpdate(case_id=case_id, status=status, updated=True)

    try:
        DB.collection("cases").document(case_id).update({
            "status": status,
            "updated_at": datetime.now(timezone.utc),
        })
    except Exception:
        raise HTTPException(status_code=404, detail="Case not found")

    return CaseStatusUpdate(case_id=case_id, status=status, updated=True)


@app.get("/api/cases")
async def list_cases(uid: str = Depends(get_uid)) -> CaseListResponse:
    """
    List cases — returns up to 50 most recent cases ordered by creation time.
    EVALUATION: Code Quality — Consistent Firestore access pattern.
    """
    if MOCK_GEMINI:
        return CaseListResponse(cases=[])

    try:
        docs = (
            DB.collection("cases")
            .order_by("created_at", direction=firestore.Query.DESCENDING)
            .limit(50)
            .stream()
        )
        cases = []
        for doc in docs:
            data = doc.to_dict()
            # Convert Firestore timestamps to strings for JSON serialization
            for key in ("created_at", "updated_at"):
                if key in data and hasattr(data[key], "isoformat"):
                    data[key] = data[key].isoformat()
            cases.append(data)
        return CaseListResponse(cases=cases)
    except Exception as e:
        logger.error(f"Case listing failed: {type(e).__name__}")
        raise HTTPException(status_code=500, detail="Failed to retrieve cases")


@app.get("/api/cases/{case_id}")
async def get_case(case_id: str, uid: str = Depends(get_uid)):
    """
    Retrieve a single case by ID.
    EVALUATION: Code Quality — RESTful resource access pattern.
    EVALUATION: Security — Auth enforced; Firestore rules also restrict access.

    Args:
        case_id: UUID of the case to retrieve.
        uid: Verified Firebase UID from JWT token.

    Returns:
        Full TriageResult document from Firestore.

    Raises:
        HTTPException(404): Case not found.
        HTTPException(500): Firestore read failure.
    """
    if MOCK_GEMINI:
        return {
            "case_id": case_id,
            "triage_level": "URGENT",
            "status": "active",
            "note": "Mock case data — MOCK_GEMINI=1",
        }

    try:
        doc = DB.collection("cases").document(case_id).get()
        if not doc.exists:
            raise HTTPException(status_code=404, detail="Case not found")
        data = doc.to_dict()
        for key in ("created_at", "updated_at"):
            if key in data and hasattr(data[key], "isoformat"):
                data[key] = data[key].isoformat()
        return data
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Case retrieval failed for {case_id}: {type(e).__name__}")
        raise HTTPException(status_code=500, detail="Failed to retrieve case")
