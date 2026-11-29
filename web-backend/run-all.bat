@echo off
setlocal

start "REST API Server - Port 8000" powershell.exe -NoExit -ExecutionPolicy Bypass -File "%~dp0rest-api-server\run.ps1"
start "WebSocket Server - Port 8001" powershell.exe -NoExit -ExecutionPolicy Bypass -File "%~dp0websocket-server\run.ps1"
