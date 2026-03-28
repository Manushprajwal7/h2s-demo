# Start CrisisLink FastAPI on http://127.0.0.1:8080 (matches frontend API_URL).
# Run from repo root:  .\scripts\run-api.ps1

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$backend = Join-Path $root "backend"
$venvPy = Join-Path $root "venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "venv not found at $venvPy. Create venv and pip install -r backend/requirements.txt" -ForegroundColor Red
    exit 1
}
Set-Location $backend
Write-Host "Starting API at http://127.0.0.1:8080  (Ctrl+C to stop)" -ForegroundColor Green
& $venvPy -m uvicorn main:app --host 127.0.0.1 --port 8080 --reload
