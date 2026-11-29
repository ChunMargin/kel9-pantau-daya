$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$VenvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[rest-api-server] Membuat virtual environment (.venv)..." -ForegroundColor Cyan
    python -m venv .venv
    Write-Host "[rest-api-server] Memasang dependensi dari requirements.txt..." -ForegroundColor Cyan
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -r requirements.txt
}

if (-not (Test-Path (Join-Path $PSScriptRoot ".env"))) {
    Copy-Item ".env.example" ".env"
    Write-Host "[rest-api-server] File .env dibuat dari .env.example." -ForegroundColor Yellow
    Write-Host "Pastikan serviceAccountKey.json sudah ada (atau set STORAGE_BACKEND=memory di .env untuk testing)." -ForegroundColor Yellow
}

Write-Host "[rest-api-server] Menjalankan REST API Server (Bagian B - Read-Only Firestore)..." -ForegroundColor Green
& $VenvPython main.py
