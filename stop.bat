@echo off
:: ============================================================================
:: DARCK ASCENSION — Windows Stop Script
:: Stops the running Flask development server (port 5000).
:: ============================================================================
setlocal enabledelayedexpansion

echo [DARCK ASCENSION] Stopping server on port 5000...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :5000') do (
    taskkill /PID %%a /F >nul 2>&1
    echo [DARCK ASCENSION] Stopped process PID %%a.
)

echo [DARCK ASCENSION] Done.
