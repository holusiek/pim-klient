@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" reset-password.py
) else (
  python reset-password.py
)
pause
