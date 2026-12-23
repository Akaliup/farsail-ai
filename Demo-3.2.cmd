@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" demo_v32.py
) else (
  python demo_v32.py
)
if errorlevel 1 pause
