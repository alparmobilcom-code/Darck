@echo off
:: ============================================================================
:: DARCK ASCENSION — Windows Install Script
:: Creates a virtualenv, installs dependencies, and copies .env.example to .env.
:: ============================================================================
setlocal enabledelayedexpansion

echo [DARCK ASCENSION] Starting Windows install...

:: Check Python availability
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not on PATH. Install Python 3.10+ from https://python.org
    pause
    exit /b 1
)

:: Create virtual environment if missing
if not exist "venv" (
    echo [DARCK ASCENSION] Creating virtual environment...
    python -m venv venv
    if %errorlevel% neq 0 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

:: Upgrade pip
echo [DARCK ASCENSION] Upgrading pip...
call venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul 2>&1

:: Install dependencies
echo [DARCK ASCENSION] Installing dependencies from requirements.txt...
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)

:: Copy .env if missing
if not exist ".env" (
    echo [DARCK ASCENSION] Creating .env from .env.example...
    copy .env.example .env >nul
    echo [DARCK ASCENSION] .env created. Review and adjust values before starting.
) else (
    echo [DARCK ASCENSION] .env already exists. Skipping.
)

echo [DARCK ASCENSION] Install complete.
echo.
echo To start the server, run: start.bat
pause
