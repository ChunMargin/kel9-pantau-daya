$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$EnvFile = Join-Path $PSScriptRoot ".env"
if (-not (Test-Path -LiteralPath $EnvFile)) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot ".env.example") -Destination $EnvFile
    Write-Host "[simulate-firestore] File .env dibuat dari .env.example." -ForegroundColor Yellow
}

Write-Host "[simulate-firestore] Menjalankan simulator data ke Cloud Firestore..." -ForegroundColor Green
python (Join-Path $PSScriptRoot "simulate_firestore.py") @args
