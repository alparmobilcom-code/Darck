@echo off
:: ============================================================================
:: DARCK ASCENSION — Windows Startup Script
:: Activates the virtualenv and starts the Flask development server.
:: ============================================================================
setlocal enabledelayedexpansion

if not exist "venv" (
    echo [ERROR] Virtual environment not found. Run install.bat first.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat

echo [DARCK ASCENSION] Starting DARCK ASCENSION server on http://127.0.0.1:5000
echo Press Ctrl+C to stop.
echo.

python app.py

pause
