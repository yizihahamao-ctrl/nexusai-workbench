@echo off
setlocal
cd /d "%~dp0"
docker compose version >nul 2>&1
if errorlevel 1 (
  echo Docker Compose is unavailable. Use start.cmd for SQLite mode.
  pause
  exit /b 1
)
docker info >nul 2>&1
if errorlevel 1 (
  echo Start the Docker engine and try again.
  pause
  exit /b 1
)
python deploy/init.py
if errorlevel 1 exit /b 1
docker compose --env-file .env.docker up -d --build --wait
if errorlevel 1 (
  docker compose --env-file .env.docker ps --all
  pause
  exit /b 1
)
for /f "tokens=2 delims==" %%p in ('findstr /b "NEXUS_PORT=" .env.docker') do echo NexusAI http://127.0.0.1:%%p/
pause
