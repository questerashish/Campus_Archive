@echo off
setlocal
cd /d "%~dp0"

set "KIOSK_MODE=0"
if /i "%~1"=="--kiosk" set "KIOSK_MODE=1"
if /i "%~1"=="-h" goto :usage
if /i "%~1"=="--help" goto :usage

if exist ".env" (
  for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
    if not "%%A"=="" set "%%A=%%~B"
  )
)

if "%PORT%"=="" set "PORT=3000"
if exist ".python_packages" (
  if "%PYTHONPATH%"=="" (
    set "PYTHONPATH=%~dp0.python_packages"
  ) else (
    set "PYTHONPATH=%~dp0.python_packages;%PYTHONPATH%"
  )
)

set "PY_CMD="
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY_CMD=.venv\Scripts\python.exe"
)
if "%PY_CMD%"=="" (
  where python >nul 2>nul
  if not errorlevel 1 (
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY_CMD=python"
  )
)
if "%PY_CMD%"=="" (
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY_CMD=py -3"
  )
)
if "%PY_CMD%"=="" (
  echo [ERROR] Python 3.10+ not found on PATH. Run install.ps1 first.
  exit /b 1
)

where ollama >nul 2>nul
if not errorlevel 1 (
  %PY_CMD% -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=1)" >nul 2>nul
  if errorlevel 1 (
    echo [..] Starting local Ollama daemon...
    start "" /B ollama serve >nul 2>nul
    timeout /t 2 /nobreak >nul
  )
)

if "%KIOSK_MODE%"=="1" (
  start "" /B powershell -NoProfile -WindowStyle Hidden -Command "$url='http://127.0.0.1:%PORT%'; for($i=0;$i -lt 45;$i++){ try { $r=Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 \"$url/api/v1/health\"; if($r.StatusCode -eq 200){ $edge=@('C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe','C:\Program Files\Microsoft\Edge\Application\msedge.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1; $chrome=@('C:\Program Files\Google\Chrome\Application\chrome.exe','C:\Program Files (x86)\Google\Chrome\Application\chrome.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1; if($chrome){ Start-Process $chrome -ArgumentList '--kiosk',$url } elseif($edge){ Start-Process $edge -ArgumentList '--kiosk',$url } else { Start-Process $url }; break } } catch {}; Start-Sleep -Seconds 1 }"
)

echo Starting MCTE Digital Archive on http://localhost:%PORT% ...
call npm run start
exit /b %ERRORLEVEL%

:usage
echo Usage: run.bat [--kiosk]
exit /b 0
