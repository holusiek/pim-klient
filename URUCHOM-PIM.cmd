@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo PIM nie jest jeszcze zainstalowany. Najpierw uruchom ZAINSTALUJ-PIM.cmd.
  pause
  exit /b 1
)
start "PIM" /min ".venv\Scripts\python.exe" app.py
timeout /t 2 /nobreak >nul
start "" "http://localhost:8000"
