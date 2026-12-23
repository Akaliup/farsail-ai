@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  where uv >nul 2>&1
  if errorlevel 1 (
    echo Please install uv for Python or follow README.md.
    pause
    exit /b 1
  )
  uv venv --python 3.12 || goto failed
  uv pip install --python ".venv\Scripts\python.exe" -r requirements.txt || goto failed
)
".venv\Scripts\python.exe" launch.py
if errorlevel 1 goto failed
exit /b 0
:failed
echo See README.md and data\api.log for details.
pause
exit /b 1
