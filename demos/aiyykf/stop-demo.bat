@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop-demo.ps1"
timeout /t 1 /nobreak >nul
exit /b 0
