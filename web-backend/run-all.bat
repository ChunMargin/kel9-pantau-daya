@echo off
setlocal

start "REST API GET Server - Port 8000" cmd /k "cd /d "%~dp0rest-api-server get-show" && python server_api_GET.py"
start "WebSocket Server - Port 8001" cmd /k "cd /d "%~dp0websocket-server" && python server_websocket.py"
