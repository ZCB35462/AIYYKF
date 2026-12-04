@echo off
python "%~dp0scripts\serving_control.py" start
exit /b %errorlevel%
