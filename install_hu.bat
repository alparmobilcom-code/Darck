@echo off
:: ============================================================================
:: DARCK ASCENSION — Windows Install Script (magyar kiírások)
:: Creates a virtualenv, installs dependencies, and copies .env.hu.example to .env.
:: ============================================================================
setlocal enabledelayedexpansion

echo [DARCK ASCENSION] Windows telepites inditas...

:: Check Python availability
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [HIBA] A Python nincs telepitett vagy nem erheto el az UTvon. Telepits Python 3.10+ a https://python.org cimerrol.
    pause
    exit /b 1
)

:: Create virtual environment if missing
if not exist "venv" (
    echo [DARCK ASCENSION] Virtual környezet letrehozasa...
    python -m venv venv
    if %errorlevel% neq 0 (
        echo [HIBA] Nem sikerult a virtual környezet letrehozasa.
        pause
        exit /b 1
    )
)

:: Upgrade pip
echo [DARCK ASCENSION] Pip frissitese...
call venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul 2>&1

:: Install dependencies
echo [DARCK ASCENSION] Függőségek telepítése requirements.txt-ből...
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [HIBA] Nem sikerult a függőségek telepítése.
    pause
    exit /b 1
)

:: Copy .env if missing
if not exist ".env" (
    echo [DARCK ASCENSION] .env letrehozasa .env.example-bol...
    copy .env.example .env >nul
    echo [DARCK ASCENSION] .env letrehozva. Ellenorzd és állítsd be az értékeket indítás előtt.
) else (
    echo [DARCK ASCENSION] .env már létezik. Kihagyva.
)

echo [DARCK ASCENSION] Telepítés teljesítve.
echo.
echo Az indításhoz futtasd: start_hu.bat
pause
