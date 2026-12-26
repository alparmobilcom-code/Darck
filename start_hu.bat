@echo off
:: ============================================================================
:: DARCK ASCENSION — Windows Startup Script (magyar kiírások)
:: Activates the virtualenv and starts the Flask development server.
:: ============================================================================
setlocal enabledelayedexpansion

if not exist "venv" (
    echo [HIBA] A virtual környezet nem található. Futtasd install_hu.bat elöl.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat

echo [DARCK ASCENSION] A DARCK ASCENSION szerver indítása http://127.0.0.1:5000
echo A leállításhoz nyomd meg a Ctrl+C billentyűt.
echo.

python app.py

pause
