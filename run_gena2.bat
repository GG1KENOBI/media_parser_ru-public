@echo off
cd /d C:\GeNA2
if exist "C:\GeNA2\logs\stdout.log" move /Y "C:\GeNA2\logs\stdout.log" "C:\GeNA2\logs\stdout.prev.log" >nul
set PYTHONIOENCODING=utf-8
"C:\Users\user\AppData\Local\Programs\Python\Python312\python.exe" -m web.app >> "C:\GeNA2\logs\stdout.log" 2>&1
