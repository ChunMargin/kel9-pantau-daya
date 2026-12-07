$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot ".env"))) {
    Copy-Item -LiteralPath ".env.example" -Destination ".env"
    Write-Host "[websocket-server] File .env dibuat dari .env.example." -ForegroundColor Yellow
}

Write-Host "[websocket-server] Menjalankan server_websocket.py..." -ForegroundColor Green
python server_websocket.py
