@echo off
:: ============================================================================
:: DARCK ASCENSION — Windows Stop Script (magyar kiírások)
:: Stops the running Flask development server (port 5000).
:: ============================================================================
setlocal enabledelayedexpansion

echo [DARCK ASCENSION] A szerver leállítása a 5000-es porton...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :5000') do (
    taskkill /PID %%a /F >nul 2>&1
    echo [DARCK ASCENSION] Leállítva a következő PID: %%a.
)

echo [DARCK ASCENSION] Kész.
