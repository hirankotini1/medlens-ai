@echo off
title AVENQRA AI - LAUNCHING TWO SEPARATE WEBSITES + SHARED API
color 0B
cd /d "%~dp0"
echo ======================================================================
echo   STARTING SHARED BACKEND + 2 SEPARATE WEBSITES (PATIENT & HOSPITAL)
echo ======================================================================
echo   1. Shared Backend API        : http://127.0.0.1:8000
echo   2. Patient Care Website      : http://127.0.0.1:8001
echo   3. Doctors ^& Hospital Staff  : http://127.0.0.1:8002
echo ======================================================================
echo.
start "Avenqra Shared Backend (8000)" cmd /c "python -m uvicorn disease_prediction.api.main:app --host 127.0.0.1 --port 8000"
start "Avenqra Patient Website (8001)" cmd /c "cd /d patient_website && python -m http.server 8001 --bind 127.0.0.1"
start "Avenqra Hospital Website (8002)" cmd /c "cd /d hospital_website && python -m http.server 8002 --bind 127.0.0.1"
timeout /t 4 /nobreak >nul
start http://127.0.0.1:8001/
start http://127.0.0.1:8002/
echo Both standalone websites are now open in your browser!
pause
