#Requires -Version 5.1
# Google Cloud one-shot setup for Windows PowerShell.
# Run from repo root:  .\scripts\gcp-setup-windows.ps1 -BillingAccountId "YOUR-BILLING-ID"
# Use ASCII-only in this file so encoding never breaks parsing.

param(
    [string] $ProjectId = "crisislink-hackathon-768e8",
    [string] $BillingAccountId = ""
)

# gcloud prints normal messages to stderr; "Stop" makes PowerShell treat them as errors.
$ErrorActionPreference = "Continue"

if (-not (Get-Command gcloud -ErrorAction SilentlyContinue)) {
    Write-Host "gcloud not found. Install Google Cloud SDK and add it to PATH." -ForegroundColor Red
    exit 1
}

Write-Host "=== Set active project ===" -ForegroundColor Cyan
gcloud config set project $ProjectId
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if ($BillingAccountId) {
    Write-Host ""
    Write-Host "=== Link billing ===" -ForegroundColor Cyan
    gcloud billing projects link $ProjectId --billing-account=$BillingAccountId
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Billing link skipped or failed (often: already linked, or quota). Continuing with API enable." -ForegroundColor Yellow
    }
} else {
    Write-Host ""
    Write-Host "Skipping billing link. Pass -BillingAccountId with an OPEN account from: gcloud billing accounts list" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "=== Enable APIs ===" -ForegroundColor Cyan
$services = @(
    "aiplatform.googleapis.com",
    "speech.googleapis.com",
    "vision.googleapis.com",
    "translate.googleapis.com",
    "texttospeech.googleapis.com",
    "language.googleapis.com",
    "firestore.googleapis.com",
    "storage.googleapis.com",
    "run.googleapis.com",
    "cloudbuild.googleapis.com",
    "artifactregistry.googleapis.com",
    "secretmanager.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "generativelanguage.googleapis.com",
    "serviceusage.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com"
)
gcloud services enable @services --project=$ProjectId
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host ""
Write-Host "=== First enabled services (sample) ===" -ForegroundColor Cyan
gcloud services list --enabled --project=$ProjectId --filter="name:googleapis.com" | Select-Object -First 25

Write-Host ""
Write-Host "=== Create service account (ok if already exists) ===" -ForegroundColor Cyan
gcloud iam service-accounts create crisislink-api --project=$ProjectId --display-name="CrisisLink API Service Account" --description="CrisisLink Cloud Run backend"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Service account create returned non-zero (often: already exists). Continuing." -ForegroundColor Yellow
}

$saEmail = "crisislink-api@${ProjectId}.iam.gserviceaccount.com"
$roles = @(
    "roles/aiplatform.user",
    "roles/datastore.user",
    "roles/storage.objectAdmin",
    "roles/secretmanager.secretAccessor",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter"
)

Write-Host ""
Write-Host "=== Grant IAM roles to $saEmail ===" -ForegroundColor Cyan
foreach ($role in $roles) {
    gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$saEmail" --role=$role
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host ""
Write-Host "=== Done ===" -ForegroundColor Green
Write-Host "Firestore: if DB already exists from Firebase, do not run create again."
Write-Host "Optional one line: gcloud firestore databases create --project=$ProjectId --location=asia-east1 --type=firestore-native"
Write-Host "Deploy rules: firebase deploy --only firestore:rules,firestore:indexes"
