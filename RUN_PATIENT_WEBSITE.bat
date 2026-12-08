@echo off
title AVENQRA PATIENT WEBSITE (Port 8001)
color 0B
cd /d "%~dp0\patient_website"
echo ======================================================================
echo       AVENQRA AI - STANDALONE PATIENT WEBSITE (http://127.0.0.1:8001)
echo ======================================================================
echo NOTE: Requires shared backend API on http://127.0.0.1:8000
echo.
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8001/"
python -m http.server 8001 --bind 127.0.0.1
pause
