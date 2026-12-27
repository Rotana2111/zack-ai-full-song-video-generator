@echo off
title Install ZACK AI FULL SONG VIDEO GENERATOR
echo ============================================================
echo   ZACK AI FULL SONG VIDEO GENERATOR - Windows Installer
echo ============================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-ZackVideoGenerator.ps1"
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Installation failed. Please check the error above.
    pause
    exit /b 1
)
echo.
echo Press any key to close...
pause >nul
