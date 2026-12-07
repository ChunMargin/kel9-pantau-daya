$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot ".env"))) {
    Copy-Item -LiteralPath ".env.example" -Destination ".env"
    Write-Host "[rest-api-server] File .env dibuat dari .env.example." -ForegroundColor Yellow
}

Write-Host "[rest-api-server] Menjalankan server_api_GET.py..." -ForegroundColor Green
python server_api_GET.py
