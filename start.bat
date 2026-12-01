@echo off
setlocal
cd /d "%~dp0"

title Nova AI Smart Speaker

:: Activate virtual environment if present
if exist "venv\Scripts\activate.bat" (
    call "venv\Scripts\activate.bat"
) else if exist ".venv\Scripts\activate.bat" (
    call ".venv\Scripts\activate.bat"
)

:: Verify Python is available
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python was not found in PATH. Please install Python or create a virtual environment.
    pause
    exit /b 1
)

:: Warn if .env is missing
if not exist ".env" (
    echo [WARNING] .env file not found. Copy .env.example to .env and add your API keys if needed.
)

set PYTHONUNBUFFERED=1

echo Starting Nova Web Console...
start "Nova Web Console" python test_server.py

:: Wait briefly for the web server to start, then open in default browser
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8000"

echo Starting Nova AI Smart Speaker...
python main.py %*

if errorlevel 1 (
    echo.
    echo Nova exited with error code %errorlevel%.
    pause
)
