$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$VenvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    Write-Host "[simulate-firestore] Membuat virtual environment (.venv)..." -ForegroundColor Cyan
    python -m venv .venv
    Write-Host "[simulate-firestore] Memasang dependensi dari requirements.txt..." -ForegroundColor Cyan
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -r requirements.txt
}

$EnvFile = Join-Path $PSScriptRoot ".env"
if (-not (Test-Path -LiteralPath $EnvFile)) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot ".env.example") -Destination $EnvFile
    Write-Host "[simulate-firestore] File .env dibuat dari .env.example." -ForegroundColor Yellow
}

Write-Host "[simulate-firestore] Menjalankan simulator data ke Cloud Firestore..." -ForegroundColor Green
& $VenvPython (Join-Path $PSScriptRoot "simulate_firestore.py") @args
