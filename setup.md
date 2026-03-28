# CrisisLink - Complete Setup Guide

This document contains every step required to set up all Google Cloud services, configure credentials, and deploy the application from scratch.

---

## Prerequisites

Install these tools on your local machine before starting.

### Required Tools

**Google Cloud SDK**
```bash
# Download from https://cloud.google.com/sdk/docs/install
# After install, initialise:
gcloud init
gcloud auth login
gcloud auth application-default login
```

**Firebase CLI**
```bash
npm install -g firebase-tools
firebase login
```

**Docker** (required for Cloud Run deployment)
Download Docker Desktop from https://www.docker.com/products/docker-desktop

**Python 3.12**
```bash
# Verify version
python --version   # must be 3.12.x
```

**Node.js 18+** (required for Firebase CLI)
```bash
node --version   # must be 18 or higher
```

---

## Step 1: Create Google Cloud Project

```bash
# Create a new project
gcloud projects create crisislink-hackathon --name="CrisisLink"

# Set it as the active project
gcloud config set project crisislink-hackathon

# Link billing account (required for most APIs)
# List your billing accounts:
gcloud billing accounts list

# Link the billing account (replace BILLING_ACCOUNT_ID with your value):
gcloud billing projects link crisislink-hackathon \
  --billing-account=BILLING_ACCOUNT_ID
```

---

## Step 2: Enable All Required APIs

Run this single command to enable every API the application uses:

```bash
gcloud services enable \
  aiplatform.googleapis.com \
  speech.googleapis.com \
  vision.googleapis.com \
  translate.googleapis.com \
  texttospeech.googleapis.com \
  language.googleapis.com \
  firestore.googleapis.com \
  storage.googleapis.com \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  secretmanager.googleapis.com \
  logging.googleapis.com \
  monitoring.googleapis.com \
  maps-embed-backend.googleapis.com \
  generativelanguage.googleapis.com
```

Wait for all APIs to enable (typically 2-3 minutes). Verify with:

```bash
gcloud services list --enabled --filter="name:googleapis.com"
```

---

## Step 3: Create Service Account for Cloud Run

The backend runs as a dedicated service account with least-privilege IAM roles.

```bash
# Create the service account
gcloud iam service-accounts create crisislink-api \
  --display-name="CrisisLink API Service Account" \
  --description="Service account for CrisisLink Cloud Run backend"

# Grant required roles (one per line for clarity)
PROJECT_ID="crisislink-hackathon"
SA_EMAIL="crisislink-api@${PROJECT_ID}.iam.gserviceaccount.com"

# Vertex AI - for Gemini calls
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/aiplatform.user"

# Firestore - for case storage
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/datastore.user"

# Cloud Storage - for audio/image uploads
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/storage.objectAdmin"

# Cloud Translation API
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/cloudtranslate.user"

# Cloud Speech-to-Text
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/speech.client"

# Cloud Vision API
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/vision.imageAnnotator"

# Cloud Text-to-Speech
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/cloudtexttospeech.user"

# Cloud Natural Language API
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/cloudlanguage.serviceAgent"

# Secret Manager - for reading credentials at runtime
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/secretmanager.secretAccessor"

# Cloud Logging - for writing structured logs
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/logging.logWriter"
```

For local development, download a service account key:

```bash
gcloud iam service-accounts keys create ./backend/service-account-key.json \
  --iam-account=$SA_EMAIL

# Set the environment variable so Google SDKs use it
export GOOGLE_APPLICATION_CREDENTIALS="$(pwd)/backend/service-account-key.json"
```

Add `service-account-key.json` to `.gitignore` immediately - never commit this file.

---

## Step 4: Set Up Firebase Project

### 4a. Create Firebase Project

1. Go to https://console.firebase.google.com
2. Click "Add project"
3. Select your existing GCP project: `crisislink-hackathon`
4. Enable Google Analytics if prompted (optional)

### 4b. Enable Firebase Authentication

1. In Firebase Console, go to "Authentication" in the left sidebar
2. Click "Get started"
3. Under "Sign-in method", enable "Anonymous"
4. Click "Save"

### 4c. Get Firebase Web Config

1. In Firebase Console, click the gear icon (Project Settings)
2. Under "Your apps", click "Add app" and select the Web icon
3. Register the app with nickname "CrisisLink Web"
4. Copy the `firebaseConfig` object - you will need it for `frontend/index.html`

The config looks like this:
```javascript
const firebaseConfig = {
  apiKey: "AIzaSy...",
  authDomain: "crisislink-hackathon.firebaseapp.com",
  projectId: "crisislink-hackathon",
  storageBucket: "crisislink-hackathon.appspot.com",
  messagingSenderId: "123456789",
  appId: "1:123456789:web:abcdef"
};
```

### 4d. Initialise Firebase CLI

From the project root directory:

```bash
firebase use --add
# Select your project: crisislink-hackathon
# Give it an alias: default

firebase init hosting
# When prompted:
#   - Public directory: frontend
#   - Single-page app (rewrite rules): Yes
#   - Overwrite index.html: No

firebase init firestore
# Accept the default rules file location
```

---

## Step 5: Set Up Firestore Database

```bash
# Create Firestore database in native mode
gcloud firestore databases create \
  --location=us-central1 \
  --type=firestore-native
```

Deploy the security rules and indexes:

```bash
# From the project root
firebase deploy --only firestore:rules,firestore:indexes
```

The Firestore security rules (in `firestore.rules`) enforce:
- Only authenticated users can create cases
- Users can only read their own cases (unless they have the `responder` role)
- Only `status` and `updated_at` fields can be updated after creation

---

## Step 6: Set Up Cloud Storage Bucket

```bash
PROJECT_ID="crisislink-hackathon"

# Create the private bucket
gcloud storage buckets create gs://crisislink-hackathon-uploads \
  --project=$PROJECT_ID \
  --location=US-CENTRAL1 \
  --uniform-bucket-level-access

# Ensure no public access
gcloud storage buckets update gs://crisislink-hackathon-uploads \
  --no-public-access-prevention=false

# Set lifecycle rule: delete files older than 30 days
cat > /tmp/lifecycle.json << 'EOF'
{
  "rule": [
    {
      "action": {"type": "Delete"},
      "condition": {"age": 30}
    }
  ]
}
EOF

gcloud storage buckets update gs://crisislink-hackathon-uploads \
  --lifecycle-file=/tmp/lifecycle.json
```

---

## Step 7: Set Up Vertex AI (Gemini)

Vertex AI uses the service account credentials configured in Step 3 - no additional setup is needed for authentication.

Verify Gemini access:

```bash
# Test that the model is accessible from your project
gcloud ai models list \
  --region=us-central1 \
  --filter="displayName:gemini"
```

If you prefer to use the Gemini API directly (without Vertex AI):

1. Go to https://makersuite.google.com/app/apikey
2. Click "Create API key"
3. Copy the key
4. Add it to `backend/.env`:
   ```
   gemini_api_key=YOUR_GEMINI_API_KEY_HERE
   ```

The application tries Vertex AI first. If Vertex AI is not configured, it automatically falls back to the direct Gemini API key.

---

## Step 8: Set Up Google Maps Platform

### 8a. Enable Maps and Get API Key

1. Go to https://console.cloud.google.com/apis/credentials
2. Click "Create credentials" and select "API key"
3. Name it "CrisisLink Maps Embed Key"

### 8b. Restrict the API Key (Important for Security)

1. Click on the newly created key to edit it
2. Under "Application restrictions", select "HTTP referrers (web sites)"
3. Add your Firebase Hosting domains:
   - `https://crisislink-hackathon.web.app/*`
   - `https://crisislink-hackathon.firebaseapp.com/*`
   - `http://localhost:*` (for local development only - remove before production)
4. Under "API restrictions", select "Restrict key"
5. Enable only: "Maps Embed API"
6. Click "Save"

### 8c. Add the Key to the Frontend

Open `frontend/index.html` and find:
```javascript
const MAPS_API_KEY = "YOUR_MAPS_EMBED_API_KEY";
```
Replace with your actual key.

---

## Step 9: Set Up Artifact Registry

```bash
# Create the Docker repository
gcloud artifacts repositories create crisislink \
  --repository-format=docker \
  --location=us-central1 \
  --description="CrisisLink backend container images"

# Configure Docker to authenticate with Artifact Registry
gcloud auth configure-docker us-central1-docker.pkg.dev
```

---

## Step 10: Set Up Cloud Build CI/CD

### 10a. Connect Your Repository

1. Go to https://console.cloud.google.com/cloud-build/triggers
2. Click "Connect repository"
3. Select your source (GitHub, GitLab, or Cloud Source Repositories)
4. Authenticate and select the CrisisLink repository

### 10b. Create Build Trigger

```bash
gcloud builds triggers create github \
  --name="crisislink-deploy" \
  --repo-name="YOUR_REPO_NAME" \
  --repo-owner="YOUR_GITHUB_USERNAME" \
  --branch-pattern="^main$" \
  --build-config="cloudbuild.yaml"
```

### 10c. Grant Cloud Build Service Account Permissions

```bash
PROJECT_ID="crisislink-hackathon"
PROJECT_NUMBER=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')
CB_SA="${PROJECT_NUMBER}@cloudbuild.gserviceaccount.com"

# Cloud Run deployment permission
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${CB_SA}" \
  --role="roles/run.admin"

# Service account user (to act as the Cloud Run service account)
gcloud iam service-accounts add-iam-policy-binding \
  crisislink-api@${PROJECT_ID}.iam.gserviceaccount.com \
  --member="serviceAccount:${CB_SA}" \
  --role="roles/iam.serviceAccountUser"

# Artifact Registry write access
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${CB_SA}" \
  --role="roles/artifactregistry.writer"
```

### 10d. Configure Firebase Deploy Token

```bash
# Generate a Firebase CI token
firebase login:ci
# Copy the token that is printed

# Add it to Cloud Build substitution variables in the trigger settings
# Name: _FIREBASE_TOKEN
# Value: the token from above
```

---

## Step 11: Configure Backend Environment Variables

### 11a. Local Development (.env file)

Create `backend/.env` (already in `.gitignore`):

```
GOOGLE_CLOUD_PROJECT=crisislink-hackathon
VERTEX_REGION=us-central1
GCS_BUCKET=crisislink-hackathon-uploads
GOOGLE_APPLICATION_CREDENTIALS=./service-account-key.json
gemini_api_key=YOUR_GEMINI_API_KEY_HERE
ALLOWED_ORIGINS=http://localhost:3000,http://localhost:5000
```

### 11b. Production (Cloud Run environment variables)

These are set automatically by `cloudbuild.yaml`. To set them manually:

```bash
gcloud run services update crisislink-api \
  --region=us-central1 \
  --set-env-vars="GOOGLE_CLOUD_PROJECT=crisislink-hackathon,VERTEX_REGION=us-central1,GCS_BUCKET=crisislink-hackathon-uploads,ALLOWED_ORIGINS=https://crisislink-hackathon.web.app"
```

---

## Step 12: Configure the Frontend

Open `frontend/index.html` and update the configuration section at the top of the `<script type="module">` block:

```javascript
const FIREBASE_CONFIG = {
  apiKey:            "YOUR_FIREBASE_API_KEY",        // From Step 4c
  authDomain:        "crisislink-hackathon.firebaseapp.com",
  projectId:         "crisislink-hackathon",
  storageBucket:     "crisislink-hackathon.appspot.com",
  messagingSenderId: "YOUR_MESSAGING_SENDER_ID",     // From Step 4c
  appId:             "YOUR_APP_ID",                  // From Step 4c
};

const API_URL = window.location.hostname === "localhost"
  ? "http://localhost:8080"
  : "YOUR_CLOUD_RUN_SERVICE_URL";                    // From Step 13

const MAPS_API_KEY = "YOUR_MAPS_EMBED_API_KEY";      // From Step 8
```

---

## Step 13: Local Development

### 13a. Install Python dependencies

```bash
cd path/to/final_project

# Create virtual environment
python -m venv venv

# Activate (Windows)
venv\Scripts\activate

# Activate (Mac/Linux)
source venv/bin/activate

# Install dependencies
pip install -r backend/requirements.txt
```

### 13b. Run the backend

```bash
# From the project root, with venv activated
cd backend
uvicorn main:app --host 0.0.0.0 --port 8080 --reload
```

The API will be available at http://localhost:8080

Test the health endpoint:
```bash
curl http://localhost:8080/health
```

### 13c. Serve the frontend

In a separate terminal, serve the frontend directory over HTTP:

```bash
# From the project root
cd frontend
python -m http.server 3000
```

Open http://localhost:3000 in your browser.

### 13d. Run Tests

```bash
# From the project root, with venv activated
python -m pytest backend/tests/ -v
```

All 90 tests should pass. Tests use `MOCK_GEMINI=1` automatically - no Google Cloud credentials are needed to run tests.

---

## Step 14: First Deployment

### 14a. Deploy backend to Cloud Run

```bash
PROJECT_ID="crisislink-hackathon"

# Build the Docker image
docker build -t us-central1-docker.pkg.dev/${PROJECT_ID}/crisislink/backend:latest ./backend

# Push to Artifact Registry
docker push us-central1-docker.pkg.dev/${PROJECT_ID}/crisislink/backend:latest

# Deploy to Cloud Run
gcloud run deploy crisislink-api \
  --image=us-central1-docker.pkg.dev/${PROJECT_ID}/crisislink/backend:latest \
  --region=us-central1 \
  --platform=managed \
  --min-instances=1 \
  --max-instances=10 \
  --memory=2Gi \
  --cpu=2 \
  --timeout=60 \
  --concurrency=80 \
  --service-account=crisislink-api@${PROJECT_ID}.iam.gserviceaccount.com \
  --set-env-vars="GOOGLE_CLOUD_PROJECT=${PROJECT_ID},VERTEX_REGION=us-central1,GCS_BUCKET=crisislink-hackathon-uploads" \
  --allow-unauthenticated
```

After deployment, note the service URL (format: `https://crisislink-api-XXXXXXXXXX-uc.a.run.app`).

**Update `frontend/index.html`** with this URL in `API_URL`.

### 14b. Deploy frontend to Firebase Hosting

```bash
# From the project root
firebase deploy --only hosting
```

The frontend will be live at:
- https://crisislink-hackathon.web.app
- https://crisislink-hackathon.firebaseapp.com

---

## Step 15: Verify All Services Are Working

Run this checklist after deployment:

```bash
CLOUD_RUN_URL="https://crisislink-api-XXXXXXXXXX-uc.a.run.app"

# 1. Health check
curl ${CLOUD_RUN_URL}/health | python -m json.tool

# 2. Verify Gemini is available (check "vertex_ai_gemini": "ok" in response)
# 3. Verify all services show "ok" (not "unavailable")

# 4. Test a real triage request (replace TOKEN with a real Firebase ID token)
curl -X POST ${CLOUD_RUN_URL}/api/triage \
  -H "Authorization: Bearer YOUR_FIREBASE_ID_TOKEN" \
  -F "text=55 year old male with crushing chest pain radiating to left arm"
```

---

## Google Services Reference

| Service | Purpose | Region |
|---|---|---|
| Vertex AI - Gemini 1.5 Flash | Core AI triage reasoning | us-central1 |
| Cloud Speech-to-Text | Voice input transcription | global |
| Cloud Vision API | Image OCR and label detection | global |
| Cloud Translation API | Language detection and translation | global |
| Cloud Text-to-Speech | Alert message audio generation | global |
| Cloud Natural Language API | Medical entity extraction | global |
| Cloud Firestore | Real-time case database | us-central1 |
| Cloud Storage | Audio and image file storage | US-CENTRAL1 |
| Firebase Authentication | Anonymous auth, JWT tokens | global |
| Firebase Hosting | Frontend CDN delivery | global |
| Google Maps Embed API | Incident location map | global |
| Cloud Run | Backend API hosting | us-central1 |
| Artifact Registry | Docker image storage | us-central1 |
| Cloud Build | CI/CD pipeline | us-central1 |

---

## Troubleshooting

### "Gemini model failed to initialise"

The health endpoint shows `"vertex_ai_gemini": "unavailable"`.

**Cause**: The service account does not have the `roles/aiplatform.user` role, or the Vertex AI API is not enabled.

**Fix**:
```bash
gcloud projects add-iam-policy-binding crisislink-hackathon \
  --member="serviceAccount:crisislink-api@crisislink-hackathon.iam.gserviceaccount.com" \
  --role="roles/aiplatform.user"
```

### "Firestore permission denied"

**Cause**: The service account is missing `roles/datastore.user`.

**Fix**: Re-run the IAM binding in Step 3.

### "Cloud Run returns 503 on triage requests"

**Cause**: Either Gemini failed to initialise, or the request timed out.

**Check the logs**:
```bash
gcloud logging read "resource.type=cloud_run_revision AND resource.labels.service_name=crisislink-api" \
  --limit=50 \
  --format="value(textPayload)"
```

### "Firebase Auth: auth/configuration-not-found"

**Cause**: Anonymous authentication is not enabled in Firebase Console.

**Fix**: Firebase Console -> Authentication -> Sign-in method -> Anonymous -> Enable.

### Tests fail with "ModuleNotFoundError: No module named 'dotenv'"

```bash
pip install python-dotenv
```

### Docker build fails on Windows

Use WSL2 or run Docker Desktop with the WSL2 backend enabled.

---

## Security Checklist Before Going Live

Run through this before any public demonstration:

- [ ] `backend/.env` is in `.gitignore` and not committed
- [ ] `service-account-key.json` is in `.gitignore` and not committed
- [ ] Google Maps API key is restricted to your Firebase Hosting domain only
- [ ] Firebase Auth anonymous sign-in is enabled
- [ ] Firestore security rules are deployed (`firebase deploy --only firestore:rules`)
- [ ] Cloud Storage bucket has uniform bucket-level access (no public objects)
- [ ] Cloud Run service account has only the roles listed in Step 3 (least privilege)
- [ ] `ALLOWED_ORIGINS` environment variable is set to your Firebase Hosting URL only in production

---

## Cost Estimates (Hackathon Demo Scale)

| Service | Free Tier | Estimated Demo Cost |
|---|---|---|
| Gemini 1.5 Flash (Vertex AI) | None | ~$0.01 per 100 requests |
| Cloud Speech-to-Text | 60 min/month free | Negligible |
| Cloud Vision API | 1,000 units/month free | Negligible |
| Cloud Translation API | 500,000 chars/month free | Negligible |
| Cloud Text-to-Speech | 1M chars/month free | Negligible |
| Cloud Natural Language | 5,000 units/month free | Negligible |
| Firestore | 50,000 reads/day free | Negligible |
| Cloud Storage | 5GB free | Negligible |
| Cloud Run | 2M requests/month free | Negligible |
| Firebase Hosting | 10GB storage free | Free |

Total estimated cost for a hackathon demo: under $1.
