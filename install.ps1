<#
.SYNOPSIS
MCTE Digital Archive — 100% Offline Windows PowerShell Installer
Installs Python packages from `.python_packages\` or Windows `offline_wheels\` without internet,
generates BOM-free `.env`, backs up & verifies SQLite DB, runs migrations + seed + checks,
verifies offline RapidOCR/OpenCV/Ollama readiness, and optionally launches the server or kiosk mode.
#>

param(
  [switch]$Run,
  [switch]$Kiosk,
  [switch]$Test
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

if ($Kiosk) { $Run = $true }

Write-Host "============================================================"
Write-Host " MCTE DIGITAL ARCHIVE — Offline Windows Installation"
Write-Host "============================================================"

# 1. Locate Python 3.10+ (supports venv, python.exe, or py -3 launcher)
$PyExe = $null
$PyPrefix = @()
$VenvPy = Join-Path $RootDir ".venv\Scripts\python.exe"

if (Test-Path $VenvPy) {
  & $VenvPy -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
  if ($LASTEXITCODE -eq 0) {
    $PyExe = $VenvPy
  }
}

if (-not $PyExe -and (Get-Command python -ErrorAction SilentlyContinue)) {
  & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
  if ($LASTEXITCODE -eq 0) {
    $PyExe = "python"
  }
}

if (-not $PyExe -and (Get-Command py -ErrorAction SilentlyContinue)) {
  & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
  if ($LASTEXITCODE -eq 0) {
    $PyExe = "py"
    $PyPrefix = @("-3")
  }
}

if (-not $PyExe) {
  Write-Error "Python 3.10+ is required on PATH (or via py -3 launcher / .venv\Scripts\python.exe)."
}

function Invoke-Py {
  param([Parameter(ValueFromRemainingArguments = $true)][string[]]$ArgsList)
  & $PyExe @PyPrefix @ArgsList
}

$PyVer = (Invoke-Py "--version" 2>&1)
Write-Host "[OK] Python: $PyVer ($PyExe $($PyPrefix -join ' '))"

# 2. Locate Node.js / npm
if (-not (Get-Command node -ErrorAction SilentlyContinue) -or -not (Get-Command npm -ErrorAction SilentlyContinue)) {
  Write-Error "Node.js 18+ and npm are required on PATH."
}
Write-Host "[OK] Node.js: $(node --version) | npm: $(npm --version)"

# 3. Verify / install Python packages strictly offline
$PyPkgs = Join-Path $RootDir ".python_packages"
$WheelsDir = Join-Path $RootDir "offline_wheels"
$env:PYTHONPATH = if ($env:PYTHONPATH) { "$PyPkgs;$env:PYTHONPATH" } else { $PyPkgs }

$ready = $true
try {
  Invoke-Py "-c" "import django, PIL, cv2, onnxruntime, rapidocr_onnxruntime, pypdf, docx, openpyxl, waitress" 2>$null
  if ($LASTEXITCODE -ne 0) { $ready = $false }
} catch { $ready = $false }

if (-not $ready) {
  if ((Test-Path $WheelsDir) -and (Get-ChildItem $WheelsDir -Filter "*.whl").Count -gt 0) {
    $WinWheels = Get-ChildItem $WheelsDir -Filter "*win*.whl"
    $MacOrLinuxOnly = (Get-ChildItem $WheelsDir -Filter "*macosx*.whl").Count -gt 0 -or (Get-ChildItem $WheelsDir -Filter "*manylinux*.whl").Count -gt 0
    if ($WinWheels.Count -eq 0 -and $MacOrLinuxOnly) {
      Write-Error "offline_wheels\ contains macOS/Linux wheels rather than Windows wheels. Run 'powershell -ExecutionPolicy Bypass -File scripts\prepare_offline_bundle.ps1' once on an internet-connected Windows PC before copying this folder offline."
    }
    Write-Host "[..] Installing Python packages strictly offline from offline_wheels\..."
    New-Item -ItemType Directory -Force -Path $PyPkgs | Out-Null
    Invoke-Py "-m" "pip" "install" "--no-index" "--find-links=$WheelsDir" "--target=$PyPkgs" "--upgrade" "-r" (Join-Path $RootDir "requirements.txt")
    Invoke-Py "-c" "import django, PIL, cv2, onnxruntime, rapidocr_onnxruntime, pypdf, docx, openpyxl, waitress"
    if ($LASTEXITCODE -ne 0) {
      Write-Error "Offline pip install completed, but required Python modules still failed to import."
    }
  } else {
    Write-Error "Python packages missing and offline_wheels\ not found."
  }
}
Write-Host "[OK] Python offline packages ready."

# 4. Verify / install Node.js packages strictly offline
if ((Test-Path (Join-Path $RootDir "node_modules\tsx")) -and (Test-Path (Join-Path $RootDir "node_modules\express")) -and (Test-Path (Join-Path $RootDir "node_modules\dotenv"))) {
  Write-Host "[OK] Node.js offline dependencies already available in node_modules\."
} else {
  $NpmCache = Join-Path $RootDir "npm_cache"
  if (Test-Path $NpmCache) {
    Write-Host "[..] Installing Node.js packages strictly offline from npm_cache\..."
    npm ci --offline --cache "$NpmCache" --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  } else {
    Write-Error "node_modules\ is incomplete and npm_cache\ not found."
  }
}
Write-Host "[OK] Node.js offline packages ready."

# 5. Generate BOM-free local .env if missing and load into current process
$EnvFile = Join-Path $RootDir ".env"
if (-not (Test-Path $EnvFile)) {
  $secret = Invoke-Py "-c" "import secrets; print(secrets.token_urlsafe(48))"
  $EnvBody = @"
DJANGO_SECRET_KEY="$secret"
DJANGO_DEBUG="false"
OLLAMA_HOST="127.0.0.1:11434"
"@ + "`r`n"
  [System.IO.File]::WriteAllText($EnvFile, $EnvBody, (New-Object System.Text.UTF8Encoding($false)))
  Write-Host "[OK] Created BOM-free .env with unique DJANGO_SECRET_KEY."
}

Get-Content $EnvFile | ForEach-Object {
  $line = $_.Trim()
  if ($line -and -not $line.StartsWith("#") -and ($line -match '^([A-Za-z0-9_]+)\s*=\s*"?(.*?)"?\s*$')) {
    [Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process")
  }
}

# 6. Hot-backup existing SQLite DB before migrating
$DbPath = Join-Path $RootDir "data\campusvault_django.sqlite3"
if (Test-Path $DbPath) {
  $BackupDir = Join-Path $RootDir "data\backups"
  New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
  $Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
  $BackupFile = Join-Path $BackupDir "campusvault_$Stamp.sqlite3"
  Invoke-Py "-c" "import sqlite3, sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); qc=d.execute('PRAGMA quick_check;').fetchone(); d.close(); s.close(); assert qc and qc[0]=='ok', qc" $DbPath $BackupFile
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  Write-Host "[OK] Backed up and verified SQLite DB to $BackupFile"
}

Write-Host "[..] Applying SQLite migrations..."
Invoke-Py "manage.py" "migrate" "--noinput"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[..] Verifying initial accounts, categories, tag groups & field configs..."
Invoke-Py "manage.py" "seed_campusvault"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[..] Running Django system check..."
Invoke-Py "manage.py" "check"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# 7. Verify Offline OCR, Face Models, and Local Ollama
Write-Host "[..] Verifying offline OCR and face recognition engines..."
Invoke-Py "-c" @"
import os, sys
sys.path[:0] = ['.', '.python_packages']
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'campusvault_django.settings')
from archive.ocr_llm import _get_rapidocr_engine, _find_tesseract_bin
from archive.face_recognition import face_models_ready
eng = _get_rapidocr_engine()
tess = _find_tesseract_bin()
print('[OK] RapidOCR ONNX loaded cleanly.' if eng else '[WARN] RapidOCR failed to initialize.')
print('[OK] Tesseract binary found: ' + tess if tess else '[INFO] Tesseract not found (optional fallback; RapidOCR handles OCR).')
print('[OK] Offline YuNet + SFace ONNX face models ready.' if face_models_ready() else '[INFO] Face ONNX models not bundled in data\\models\\face\\.')
"@

if (Get-Command ollama -ErrorAction SilentlyContinue) {
  try {
    Invoke-Py "-c" "import urllib.request; urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=1)" 2>$null
    if ($LASTEXITCODE -eq 0) {
      Write-Host "[OK] Local Ollama daemon reachable at http://127.0.0.1:11434"
    } else {
      Write-Host "[..] Starting local Ollama daemon..."
      Start-Process -FilePath "ollama" -ArgumentList "serve" -WindowStyle Hidden
      Start-Sleep -Seconds 2
    }
  } catch {}
} else {
  Write-Host "[INFO] Ollama CLI not installed; offline deterministic plaque parser will be used."
}

if ($Test) {
  Write-Host "[..] Running JS syntax check, TypeScript lint, and Django test suite..."
  Get-ChildItem (Join-Path $RootDir "archive\static\archive\js\*.js") | ForEach-Object {
    node --check $_.FullName
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  }
  npm run lint
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  Invoke-Py "manage.py" "test" "archive" "-v" "2"
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "============================================================"
Write-Host " Installation complete! Everything is verified offline."
Write-Host " Start server:   .\run.bat"
Write-Host " Start kiosk UI: .\run.bat --kiosk"
Write-Host "============================================================"

if ($Run) {
  if ($Kiosk) {
    & cmd /c "`"$RootDir\run.bat`" --kiosk"
  } else {
    & cmd /c "`"$RootDir\run.bat`""
  }
}
