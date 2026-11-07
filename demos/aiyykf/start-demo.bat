@echo off
chcp 65001 >nul
setlocal

set "ROOT=%~dp0"
set "BACKEND=%ROOT%backend"
set "FRONTEND=%ROOT%frontend"
set "PY=%ROOT%..\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

set "LOGDIR=%ROOT%var\logs"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"

set "PYTHONPATH=%BACKEND%\src"
set "AIYYKF_ROOT=%ROOT%"

"%PY%" -c "from pathlib import Path; from aiyykf.data.fixtures import build_fixture; build_fixture('toy-lifecycle-v1', Path(r'%ROOT%var'))" >"%LOGDIR%\fixture.log" 2>&1

powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "Start-Process -FilePath '%PY%' -ArgumentList '-m','uvicorn','aiyykf.main:create_app_factory','--factory','--host','127.0.0.1','--port','8765' -WorkingDirectory '%BACKEND%' -WindowStyle Hidden -RedirectStandardOutput '%LOGDIR%\api.log' -RedirectStandardError '%LOGDIR%\api-err.log'"

powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "Start-Process -FilePath 'cmd' -ArgumentList '/c','npm run dev' -WorkingDirectory '%FRONTEND%' -WindowStyle Hidden -RedirectStandardOutput '%LOGDIR%\web.log' -RedirectStandardError '%LOGDIR%\web-err.log'"

start "" http://localhost:5173/

echo [OK] AIYYKF demo started in background.
echo      UI  http://localhost:5173/
echo      API http://127.0.0.1:8765/health/live
echo      Logs %LOGDIR%
echo      Stop: stop-demo.bat
exit /b 0
