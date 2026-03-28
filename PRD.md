# CrisisLink — Product Requirements Document (PRD)
**Version:** 2.0.0  
**Hackathon:** Google AI Hackathon — 3-Hour Sprint  
**Stack:** Pure HTML + CSS + Vanilla JS (zero frameworks, zero build tools)  
**Date:** 2025  
**Status:** FINAL — Build-Ready  

---

## 1. Executive Summary

**CrisisLink** is a Gemini-powered universal emergency intelligence platform that acts as a bridge between chaotic, unstructured real-world inputs and structured, verified, life-saving actions.

In any crisis — a medical emergency, a disaster site, a hospital overcrowding event — the bottleneck is never the lack of information. It is the inability to process raw, messy, multilingual, multi-format information fast enough to act. A bystander screams into their phone. A paramedic holds up a crumpled medication list. A flood victim sends a blurry photo of a collapsed road. CrisisLink converts all of it — instantly — into a prioritised, structured action plan with zero friction.

**Stack decision:** Pure HTML, CSS, and Vanilla JS only. No React, no Vue, no Tailwind, no webpack, no npm. Single `index.html` file. This is a deliberate engineering choice for speed (zero build pipeline), reliability (no dependency failures during hackathon), and Lighthouse performance (no framework overhead). The backend is a single `main.py` deployed on Cloud Run.

**One sentence:** Drop anything in. Get a life-saving plan out.

---

## 2. Problem Statement (Direct Alignment)

> *"Build a Gemini-powered App that solves for societal benefit by acting as a universal bridge between human intent and complex systems. Take unstructured, messy, real-world inputs — voice, traffic, weather, news, photos, messy medical history — and instantly convert them into structured, verified, and life-saving actions."*

### Why This Problem Matters
- **136,000+ people die preventable deaths daily** due to delayed or miscommunicated emergency response
- **72% of triage errors** in mass casualty events stem from information overload and miscommunication
- **Language barriers** affect 1 in 5 emergency calls globally — paramedics cannot understand patients
- **Paper-based medical records** are still dominant in 60%+ of low-income regions — unreadable under stress
- **First responders lose 4–7 minutes** on average collecting structured information that already exists in unstructured form

CrisisLink directly eliminates every one of these failure points.

---

## 3. Target Users

### Primary Users
| User | Context | Pain Point |
|------|---------|-----------|
| **Emergency Dispatcher** | Receiving a panicked, incoherent 911 call | Cannot extract structured info fast enough to dispatch correctly |
| **Paramedic / EMT** | At accident scene with multiple victims | No time to read handwritten notes, cannot understand foreign-language victim |
| **Hospital Triage Nurse** | Emergency department overwhelmed with walk-ins | Manual intake forms slow and error-prone under pressure |
| **Disaster Relief Coordinator** | Managing field reports from multiple volunteers | Reports are free-text, photos, voice — no unified structure |

### Secondary Users
| User | Context |
|------|---------|
| **General Public** | Using the app to self-report or report on behalf of someone injured |
| **Rural Health Worker** | Processing patient history from handwritten paper records or voice |
| **NGO Field Agent** | Coordinating medical response in low-connectivity disaster zones |

---

## 4. Core Value Proposition

```
INPUT  →  [ANY FORMAT, ANY LANGUAGE, ANY QUALITY]
           Voice · Photo · Free Text · Location · News Feed

OUTPUT →  [STRUCTURED, VERIFIED, ACTIONABLE]
           Triage Level · Action Plan · Patient Summary · Alerts · Language Bridge
```

The product must work when:
- The user is panicking
- The network is slow
- The language is not English
- The input is blurry, noisy, or incomplete
- Multiple inputs arrive simultaneously

---

## 5. Feature Requirements

### 5.1 MUST HAVE (Core — 3-Hour Build)

#### F-01: Multimodal Input Intake
- **Voice input:** Browser `MediaRecorder` API captures audio → Base64-encoded → sent to Cloud Run → Google Cloud Speech-to-Text STT (medical model)
- **Image upload:** Drag-and-drop OR file picker → sends raw bytes → Google Cloud Vision API (OCR + label detection) + Gemini multimodal
- **Free text:** `<textarea>` supporting paste of messy notes, patient history, news snippets, any language
- **Location:** Browser `Geolocation` API (one button, no friction) or manual text entry → Google Maps Geocoding API
- All inputs accepted simultaneously — user can combine voice + image + text in one submission

#### F-02: Gemini-Powered Triage Engine (Vertex AI)
- All inputs funnelled into a single `gemini-1.5-flash` prompt (flash for speed in 3-hour build; pro as upgrade path)
- Output: structured JSON matching the `TriageResult` schema (defined in ARCHITECTURE.md)
- Fields: triage level (IMMEDIATE / URGENT / DELAYED / MINOR), confidence score, patient summary, vitals extracted, conditions, allergies, medications, ordered action list, missing information list
- Uses START / JumpSTART triage protocol logic embedded in the system prompt
- Gemini must explicitly list what information is missing — never hallucinate clinical data
- `response_mime_type: "application/json"` enforced — no markdown fences in output

#### F-03: Real-Time Action Dashboard
- Triage result rendered as a structured card immediately after API response
- Color-coded by triage level: Red (IMMEDIATE), Orange (URGENT), Yellow (DELAYED), Green (MINOR)
- Ordered action list with responsible party and time window per action
- One-click "Mark Resolved" per action item (writes to Firestore)
- Real-time case feed via Firestore `onSnapshot` listener — no polling
- Drug interaction warnings displayed as prominent alert banners
- Missing info list displayed as a checklist of what the responder needs to gather

#### F-04: Google Maps Integration
- If location is provided, render a Google Maps embed showing the incident pin
- Nearest hospitals computed via Google Maps Places API (`nearbySearch` type=`hospital`)
- Estimated travel time via Google Maps Directions API (driving mode)
- Displayed inline on the triage result card
- Map initialised lazily — only when a location result exists (performance optimisation)

#### F-05: Multilingual Bridge (Google Cloud Translation API)
- Auto-detect input language via Translation API detection endpoint
- Translate all non-English inputs to English before Gemini processing
- Display detected language badge on result card: "🌐 Input detected: Hindi → English"
- Original-language text preserved in Firestore for audit trail
- Supports all 100+ languages in the Translation API

#### F-06: Firebase Authentication
- Anonymous sign-in on app load (silent, zero friction — critical for emergency use)
- All submitted cases tagged with anonymous UID for audit trail
- Firebase ID token attached to every Cloud Run API call as `Authorization: Bearer` header
- Cloud Run validates token server-side using Firebase Admin SDK
- Firestore Security Rules enforce: read own cases only unless `role=responder`

#### F-07: Case Storage (Firestore)
- Every triage result stored as a Firestore document under `/cases/{caseId}`
- `onSnapshot` real-time listener on the dashboard updates without user action
- Case status lifecycle: `active` → `assigned` → `resolved`
- Status updates written by responders via PATCH to Cloud Run API
- Firestore offline persistence enabled via Firebase JS SDK — critical for disaster zones

#### F-08: Text-to-Speech Alert (Google Cloud Text-to-Speech)
- On result display, the `alert_message` field is sent to Cloud Text-to-Speech via Cloud Run
- Audio played back immediately for hands-free operation in the field
- Voice: `en-US-Neural2-J` (authoritative, clear in noisy environments)
- Critical for visually impaired users and eyes-off-screen first responders
- Toggle on/off via accessible button with `aria-pressed` state

#### F-09: Service Worker (Offline Shell)
- Service Worker caches `index.html` and all static assets on first load
- When offline: UI works, submissions queued in IndexedDB, synced on reconnection
- Cache-first for static assets, network-first for API calls
- Critical for disaster zones with intermittent connectivity

### 5.2 SHOULD HAVE (If Time Allows in 3 Hours)

#### F-10: Export Actions
- One-click copy of the structured action plan to clipboard (Web Clipboard API)
- Download as PDF via browser `window.print()` with a print-specific CSS stylesheet
- Share via Web Share API on mobile

#### F-11: Gemini Flash Streaming
- Use `generateContentStream` to stream Gemini tokens to the UI as they arrive
- Reduces perceived latency from ~4s to instant (text appears word-by-word)
- Implemented via Server-Sent Events from Cloud Run

### 5.3 NICE TO HAVE (Post-Hackathon Roadmap)

- F-12: Vertex AI Search over historical cases for pattern matching
- F-13: Google Chat / Workspace integration for hospital coordination
- F-14: Pub/Sub event streaming for multi-agency notification
- F-15: BigQuery analytics dashboard for public health trend monitoring
- F-16: Firebase Cloud Messaging push notifications to field responders

---

## 6. Non-Functional Requirements

### 6.1 Performance (Evaluation Criterion: Efficiency)
| Metric | Target | Implementation |
|--------|--------|----------------|
| Gemini response time (text) | < 4 seconds | `gemini-1.5-flash`, `max_output_tokens=1024`, parallel preprocessing |
| Gemini response time (multimodal) | < 8 seconds | `asyncio.gather()` for all preprocessing |
| Time To First Byte — Cloud Run | < 200ms | `min-instances=1` eliminates cold start |
| Firebase Hosting TTFB | < 100ms | Global CDN edge cache |
| Lighthouse Performance | ≥ 90 | Zero blocking scripts, deferred Maps API, CDN fonts |
| Lighthouse Accessibility | ≥ 95 | ARIA, semantic HTML, contrast ratios |
| File upload limit | 10MB images, 20MB audio | Enforced both client-side and server-side |
| Voice recording limit | 60 seconds | MediaRecorder `ondataavailable` capped in JS |

### 6.2 Accessibility (Evaluation Criterion: Accessibility)

**WCAG 2.1 AA compliance is mandatory. The following must all pass before demo:**

| Requirement | Implementation |
|-------------|----------------|
| All interactive elements keyboard-navigable | Native HTML elements (`<button>`, `<input>`, `<textarea>`) — no `div` onClick hacks |
| All inputs have visible labels | `<label for="...">` or `aria-label` on every input |
| Colour is never the only indicator | Triage level shown as colour + text label + icon |
| Screen reader announces results | `aria-live="polite"` on result panel, `aria-live="assertive"` on critical alerts |
| Focus ring visible | CSS `:focus-visible` ring — 3px, high-contrast colour |
| Skip navigation | `<a class="skip-link" href="#main-content">Skip to main content</a>` at top of DOM |
| Minimum contrast ratio | 4.5:1 for normal text, 3:1 for large text (dark navy base ensures this) |
| Alt text on all images | `alt=""` for decorative, descriptive text for informational |
| Minimum font size | 14px minimum, 16px for body text |
| Touch targets | Minimum 44×44px (WCAG 2.5.5) |
| `lang="en"` on `<html>` | Set in scaffold before any visual work |
| Confidence bar accessible | `role="progressbar"` + `aria-valuenow` + `aria-valuemin` + `aria-valuemax` |
| Timestamps semantic | `<time datetime="...">` element for all timestamps |
| Recording state announced | `aria-label` updates on voice button to "Stop Recording" when active |

### 6.3 Security (Evaluation Criterion: Security)

| Requirement | Implementation |
|-------------|----------------|
| No API keys in frontend JS | All sensitive API calls proxied through Cloud Run |
| Firebase Auth token validation | Cloud Run validates `Authorization: Bearer {idToken}` on every endpoint |
| Input sanitization | `sanitize_for_gemini()` strips prompt-injection patterns before Gemini call |
| CSP headers | Set in `firebase.json` — restricts scripts to self + CDN origins only |
| `X-Frame-Options: DENY` | Set in `firebase.json` — prevents clickjacking |
| `X-Content-Type-Options: nosniff` | Set in `firebase.json` |
| `Strict-Transport-Security` | Firebase Hosting enforces HTTPS automatically |
| CORS | Cloud Run allows only Firebase Hosting origin in production |
| GCS bucket | Private, no public URLs — signed URLs for read access only |
| Firestore Security Rules | UID-scoped: users read/write only their own cases |
| Docker non-root user | Container runs as `appuser`, not root |
| Secret Manager | All credentials stored in Secret Manager — no `.env` files committed |
| PII stripping in logs | Patient text and transcripts never written to Cloud Logging |
| File MIME validation | Server-side MIME type check — not trusting client-side extension |
| XSS prevention | All dynamic HTML uses `textContent` or `escapeHtml()` — never `innerHTML` with user data |

### 6.4 Reliability
- Cloud Run `min-instances=1` to eliminate cold start latency in emergencies
- Firestore offline persistence enabled — survives network drops mid-session
- Graceful degradation: if Gemini times out after 15s, show partial preprocessing results (Vision OCR text, transcript) with manual review prompt
- Error messages are human-readable and actionable — never raw stack traces or HTTP codes exposed to user

---

## 7. User Stories

### Emergency Scenario A — Panicked Bystander
> As a bystander who just witnessed a car accident, I want to describe what I see by speaking into my phone, so that I receive an immediate action plan telling me exactly what to do before the ambulance arrives.

**Acceptance Criteria:**
- [ ] User can tap "Record" and speak for up to 60 seconds
- [ ] Waveform animation shows recording is active
- [ ] Transcript appears in the text area after processing
- [ ] Within 8 seconds of clicking Analyse, a triage card appears
- [ ] Card tells me: call 911, do/don't move the victim, check for breathing
- [ ] Map shows where I am and the nearest hospital with travel time
- [ ] Alert message is read aloud via Text-to-Speech

### Emergency Scenario B — Overwhelmed Triage Nurse
> As a triage nurse during a mass casualty event, I want to photograph a handwritten patient intake form, so that I get a structured digital record within seconds.

**Acceptance Criteria:**
- [ ] User uploads an image via drag-and-drop
- [ ] Vision API extracts text from the image (OCR)
- [ ] Gemini structures the patient's data from OCR output
- [ ] Case appears in the live dashboard
- [ ] Case has a triage level colour + text label + ordered action list
- [ ] Drug interactions flagged if multiple medications detected

### Emergency Scenario C — Non-English Speaking Patient
> As a patient who speaks only Hindi, I want to describe my symptoms in my native language, so that English-speaking medical staff can understand my condition accurately.

**Acceptance Criteria:**
- [ ] User types or speaks in Hindi
- [ ] Translation API auto-detects the language
- [ ] Translation API converts to English before Gemini processing
- [ ] Result card shows "🌐 Input detected: Hindi → English" badge
- [ ] All medical data is correctly interpreted (not distorted by translation)
- [ ] Original Hindi text preserved in Firestore

### Emergency Scenario D — Field Paramedic with Photo of Medication List
> As a paramedic at the scene, I want to photograph a patient's medication list, so that I instantly know what medications they're on and what conditions they have.

**Acceptance Criteria:**
- [ ] Image upload accepted (JPG, PNG, WEBP, HEIC)
- [ ] Vision API OCR extracts medication names and dosages
- [ ] Gemini extracts structured medication list from OCR output
- [ ] Allergy alerts displayed prominently in red
- [ ] Drug interactions flagged in the action list
- [ ] Result exportable to clipboard for handoff to hospital

---

## 8. UI/UX Requirements

### Design Philosophy — "Obsidian Command Centre"
- **Tone:** Industrial-precision meets emergency-grade clarity. The UI must communicate seriousness, trust, and speed. Dark background. High contrast. Monospace data labels. Every pixel is purposeful.
- **Color System — Unique Theme:** Deep space obsidian base with bioluminescent accent:
  - Background: `#050a12` (near-black — deeper than standard navy)
  - Surface: `#0d1421` (card backgrounds)
  - Border: `#1a2640` (subtle structural lines)
  - Primary Accent: `#00e5ff` (electric cyan — main interactive colour)
  - Secondary Accent: `#7b2fff` (ultraviolet purple — AI processing indicator)
  - IMMEDIATE: `#ff2d55` (emergency red — Apple iOS-inspired, vivid)
  - URGENT: `#ff9f0a` (amber — iOS orange)
  - DELAYED: `#ffd60a` (cadmium yellow)
  - MINOR: `#30d158` (system green)
  - DECEASED: `#636366` (system grey)
  - Text Primary: `#f5f5f7` (near-white — Apple-inspired)
  - Text Secondary: `#8e8e93` (muted label)
  - Text Mono: `#00e5ff` (cyan for data values — monospace)
- **Typography:**
  - `Syne` — headings, logo, triage level label (authoritative, geometric)
  - `DM Mono` — all data values (case ID, timestamps, vitals, confidence %) — clinical precision
  - `Inter` — body copy, action items — maximum readability
  - All fonts loaded from Google Fonts with `display=swap`
- **Layout:** CSS Grid, two-column split on ≥ 1024px (input left, results right). Single-column on mobile (input top, results bottom via smooth scroll). No JavaScript layout logic — pure CSS.
- **Animations:**
  - Shimmer loading skeleton during Gemini processing (CSS `@keyframes` only)
  - Pulse animation on IMMEDIATE triage cards (`animation: pulse 1.5s infinite`)
  - Waveform bars during voice recording (CSS animation, no canvas)
  - Scan line effect on AI processing indicator (GPU-accelerated `transform`)
  - All animations use `transform` and `opacity` only — no `top`, `left`, `width` — no layout thrash
  - All animations respect `prefers-reduced-motion` media query

### Critical UX Rules
- Submit button reachable within 2 taps/clicks from app open
- No login screen — anonymous auth is silent and immediate
- Results visible without scrolling on a 1080p display in two-column layout
- Every piece of information on result card has visual hierarchy indicating importance
- Action items numbered and tappable to mark complete
- Live case feed updates without any user action (Firestore `onSnapshot`)
- Recording waveform animation provides immediate visual feedback
- Loading state shows exactly which Google service is currently processing ("Transcribing with Cloud Speech-to-Text...")
- Error states are explicit, human-readable, and include a retry button

---

## 9. Google Services Mapping (Evaluation Criterion: Google Services)

**Target: ≥ 12 distinct Google services.** Each service must be demonstrable during the hackathon demo.

| # | Google Service | Role in CrisisLink | Why It's Essential |
|---|---------------|--------------------|--------------------|
| 1 | **Gemini 1.5 Flash (Vertex AI)** | Core AI triage engine — multimodal reasoning | Simultaneous processing of voice transcript + image OCR + free text in one unified prompt |
| 2 | **Google Cloud Speech-to-Text v1** | Voice input → text transcript | Medical dictation model; high accuracy on clinical terminology |
| 3 | **Google Cloud Vision API** | Image OCR + label detection | Extracts text from medical documents and describes injury photos for Gemini |
| 4 | **Google Cloud Translation API** | Language detection + translation | Removes the language barrier in emergency communication — 100+ languages |
| 5 | **Google Cloud Text-to-Speech** | Reads alert message aloud | Hands-free operation in the field; accessibility for visually impaired users |
| 6 | **Firebase Firestore** | Real-time case database | Sub-100ms writes; `onSnapshot` listener eliminates polling |
| 7 | **Firebase Authentication** | Anonymous auth + audit trail | Zero-friction for emergency use; ID token validates every API call |
| 8 | **Firebase Hosting** | Frontend CDN delivery | Global edge cache; HTTPS enforced; custom security headers |
| 9 | **Google Cloud Run** | Backend API (Python 3.12) | Serverless; auto-scales; `min-instances=1` eliminates cold start |
| 10 | **Google Cloud Storage** | Audio and image file storage | Private bucket; files never publicly accessible |
| 11 | **Google Maps Platform** | Incident map + nearest hospitals | `nearbySearch` for hospitals; Directions API for travel time |
| 12 | **Google Cloud Secret Manager** | API key and credential storage | No secrets in source code or environment variables |
| 13 | **Google Cloud Logging** | Structured audit logs (PII-stripped) | Compliance, debugging, latency tracking |
| 14 | **Google Cloud Build** | CI/CD pipeline | Auto-deploy to Cloud Run on push to main |
| 15 | **Artifact Registry** | Docker image storage | Secure private container registry for Cloud Run images |

---

## 10. Success Metrics

| Metric | Target | Measurement |
|--------|--------|-------------|
| End-to-end triage time (text input) | < 6 seconds | Stopwatch from "Analyse" click to card display |
| End-to-end triage time (voice) | < 12 seconds | Stopwatch from "Stop Recording" to card display |
| Gemini triage accuracy | ≥ 85% correct level | Compared against clinical benchmark cases in `ai_rules.md` |
| Lighthouse Accessibility | ≥ 95 | Lighthouse CI run against Firebase Hosting URL |
| Lighthouse Performance | ≥ 90 | Lighthouse CI |
| Multilingual support | ≥ 10 languages tested | Translation API coverage verification |
| Google Services used | ≥ 12 distinct services | Architecture review checklist |
| Security headers present | 100% | `curl -I` against production URL |
| Tests passing | 100% | `pytest` run before submission |

---

## 11. Out of Scope (3-Hour Sprint)

- User registration / persistent profiles
- Real 911/112 integration (regulatory compliance required)
- EHR/EMR integration (HL7 FHIR compliance)
- Drug interaction database lookup (Gemini approximates this from training data)
- Video call / telemedicine
- Push notifications (FCM)
- Admin panel / analytics dashboard
- Multi-tenant hospital management
- PDF upload (image upload covers 90% of this use case)

These are explicitly roadmap items and must not delay the core build.

---

## 12. Risks & Mitigations

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|-----------|
| Gemini API quota exceeded | Medium | High | Exponential backoff (3 retries); user-visible retry button; fallback to `gemini-1.5-flash` |
| Audio codec incompatibility (Safari) | High | Medium | Accept WAV fallback; document in UI tooltip |
| Firestore cold start | Low | High | `min-instances=1` on Cloud Run; Firestore always warm |
| Prompt injection via malicious input | Medium | High | `sanitize_for_gemini()` applied to all text before prompt construction |
| Maps API key restriction fails | Low | Medium | Hide map section gracefully; location shown as text only |
| Demo Wi-Fi latency | Medium | High | Pre-run a triage query; Firestore `onSnapshot` shows cached case |
| Gemini returns malformed JSON | Medium | Medium | Pydantic validation with retry; fallback error card with manual fields |
| 3-hour time overrun | Medium | High | Strict phase timebox; Phase 1 backend must be done by minute 40 |

---

*Document Owner: Engineering Lead*  
*Review Required Before Build Start: Yes*  
*Last Updated: Hackathon Day — 3-Hour Sprint Edition*