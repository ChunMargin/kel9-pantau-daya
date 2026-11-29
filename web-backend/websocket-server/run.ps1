$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$VenvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[websocket-server] Membuat virtual environment (.venv)..." -ForegroundColor Cyan
    python -m venv .venv
    Write-Host "[websocket-server] Memasang dependensi dari requirements.txt..." -ForegroundColor Cyan
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -r requirements.txt
}

if (-not (Test-Path (Join-Path $PSScriptRoot ".env"))) {
    Copy-Item ".env.example" ".env"
    Write-Host "[websocket-server] File .env dibuat dari .env.example." -ForegroundColor Yellow
}

Write-Host "[websocket-server] Menjalankan Python WebSocket Bridge..." -ForegroundColor Green
& $VenvPython main.py
