@echo off
title AVENQRA CLINICAL - DOCTORS & HOSPITAL STAFF WEBSITE (Port 8002)
color 0A
cd /d "%~dp0\hospital_website"
echo ======================================================================
echo   AVENQRA CLINICAL - DOCTORS ^& HOSPITAL STAFF (http://127.0.0.1:8002)
echo ======================================================================
echo NOTE: Requires shared backend API on http://127.0.0.1:8000
echo.
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8002/"
python -m http.server 8002 --bind 127.0.0.1
pause
