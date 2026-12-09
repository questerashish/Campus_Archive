#!/usr/bin/env bash
# MCTE Digital Archive — 100% Offline Installer (macOS / Linux)
# Installs from bundled `.python_packages/`, `offline_wheels/`, `node_modules/`, or `npm_cache/`
# with zero internet requests, migrates & seeds SQLite, verifies OCR + checks, and optionally starts the server.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

RUN_AFTER=0
RUN_TESTS=0
KIOSK_MODE=0

for arg in "$@"; do
  case "$arg" in
    --run) RUN_AFTER=1 ;;
    --test) RUN_TESTS=1 ;;
    --kiosk) KIOSK_MODE=1; RUN_AFTER=1 ;;
    -h|--help)
      cat <<EOF
Usage: ./install.sh [--run] [--kiosk] [--test]
  (no args)   Verify/install Python & Node dependencies offline, create .env, migrate & seed DB
  --run       Start the MCTE Digital Archive server immediately after installation
  --kiosk     Start server and open browser in fullscreen kiosk mode (best-effort)
  --test      Run full offline Django test suite & lint checks after installation
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $arg (use --help for usage)"
      exit 1
      ;;
  esac
done

echo "============================================================"
echo " MCTE DIGITAL ARCHIVE — 100% Offline Installation"
echo "============================================================"

# 1. Locate Python 3
PYTHON_BIN=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then
      PYTHON_BIN="$(command -v "$cand")"
      break
    fi
  fi
done
if [ -z "$PYTHON_BIN" ]; then
  echo "[ERROR] Python 3.10+ is required but was not found on PATH." >&2
  exit 1
fi
echo "[OK] Python: $("$PYTHON_BIN" --version) ($PYTHON_BIN)"

# 2. Locate Node.js / npm
if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "[ERROR] Node.js 18+ and npm are required but were not found on PATH." >&2
  exit 1
fi
echo "[OK] Node.js: $(node --version) | npm: $(npm --version)"

# 3. Install Python dependencies 100% offline (prefer pre-bundled .python_packages or offline_wheels/)
WHEELS_DIR="$ROOT_DIR/offline_wheels"
PY_PKGS_DIR="$ROOT_DIR/.python_packages"

python_deps_ready() {
  PYTHONPATH="$PY_PKGS_DIR${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON_BIN" -c "
import django, PIL, cv2, onnxruntime, rapidocr_onnxruntime, pypdf, docx, openpyxl, waitress
" >/dev/null 2>&1
}

if python_deps_ready; then
  echo "[OK] Python offline dependencies already available (Django, Waitress, RapidOCR, ONNX Runtime, OpenCV, Pillow, pypdf, python-docx, openpyxl)."
elif [ -d "$WHEELS_DIR" ] && [ "$(ls -A "$WHEELS_DIR" 2>/dev/null || true)" != "" ]; then
  echo "[..] Installing Python packages strictly offline from $WHEELS_DIR into .python_packages/..."
  mkdir -p "$PY_PKGS_DIR"
  "$PYTHON_BIN" -m pip install \
    --no-index \
    --find-links="$WHEELS_DIR" \
    --target="$PY_PKGS_DIR" \
    --upgrade \
    -r "$ROOT_DIR/requirements.txt"
  python_deps_ready
  echo "[OK] Installed Python dependencies from offline_wheels/."
else
  echo "[ERROR] Required Python packages (Django / Waitress / RapidOCR / OpenCV / Pillow / pypdf / python-docx / openpyxl) are missing" >&2
  echo "        and no 'offline_wheels/' directory was found." >&2
  echo "        On an online workstation, run: ./scripts/prepare_offline_bundle.sh" >&2
  exit 1
fi

# 4. Verify / install Node.js dependencies strictly offline
if [ -d "$ROOT_DIR/node_modules/tsx" ] && [ -d "$ROOT_DIR/node_modules/express" ] && [ -d "$ROOT_DIR/node_modules/dotenv" ]; then
  echo "[OK] Node.js offline dependencies already available in node_modules/."
elif [ -d "$ROOT_DIR/npm_cache" ]; then
  echo "[..] Installing Node.js packages strictly offline from npm_cache/..."
  npm ci --offline --cache "$ROOT_DIR/npm_cache" --no-audit --no-fund
  echo "[OK] Installed Node.js packages offline."
else
  echo "[ERROR] node_modules/ is incomplete and no npm_cache/ bundle was found for offline install." >&2
  exit 1
fi

# 5. Generate local .env with cryptographic DJANGO_SECRET_KEY if not already configured
if [ ! -f "$ROOT_DIR/.env" ]; then
  GEN_SECRET="$("$PYTHON_BIN" -c "import secrets; print(secrets.token_urlsafe(48))")"
  cat > "$ROOT_DIR/.env" <<EOF
DJANGO_SECRET_KEY="$GEN_SECRET"
DJANGO_DEBUG="false"
OLLAMA_HOST="127.0.0.1:11434"
EOF
  echo "[OK] Generated local .env with unique 64-char DJANGO_SECRET_KEY."
else
  echo "[OK] Using existing .env configuration."
fi

# Export .env for management commands below
set -a
# shellcheck disable=SC1091
source "$ROOT_DIR/.env"
set +a

# 6. Backup existing SQLite database before any update/migration, then verify schema & initial seed (preserves existing data)
if [ -f "$ROOT_DIR/data/campusvault_django.sqlite3" ]; then
  mkdir -p "$ROOT_DIR/data/backups"
  BACKUP_FILE="$ROOT_DIR/data/backups/campusvault_$(date +%Y%m%d_%H%M%S).sqlite3"
  "$PYTHON_BIN" -c "
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
qc = dst.execute('PRAGMA quick_check;').fetchone()
dst.close()
src.close()
if not qc or str(qc[0]).lower() != 'ok':
    raise SystemExit(f'Backup integrity check failed: {qc}')
" "$ROOT_DIR/data/campusvault_django.sqlite3" "$BACKUP_FILE"
  echo "[OK] Backed up and verified SQLite DB to $BACKUP_FILE"
fi

echo "[..] Applying SQLite migrations..."
"$PYTHON_BIN" manage.py migrate --noinput

echo "[..] Verifying initial accounts, categories, tag groups & field configs (preserving existing data)..."
"$PYTHON_BIN" manage.py seed_campusvault

echo "[..] Running Django system check..."
"$PYTHON_BIN" manage.py check

# 7. Check Offline OCR & Local Ollama (100% local, zero downloads)
echo "[..] Verifying offline OCR engines..."
"$PYTHON_BIN" -c "
import os, sys
sys.path[:0] = ['.', '.python_packages']
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'campusvault_django.settings')
from archive.ocr_llm import _get_rapidocr_engine, _find_tesseract_bin
eng = _get_rapidocr_engine()
tess = _find_tesseract_bin()
print('[OK] RapidOCR ONNX loaded cleanly.' if eng else '[WARN] RapidOCR failed to initialize.')
print('[OK] Tesseract binary found: ' + tess if tess else '[INFO] Tesseract not found (optional fallback; RapidOCR handles OCR).')
"

if command -v ollama >/dev/null 2>&1; then
  if "$PYTHON_BIN" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=1)" >/dev/null 2>&1; then
    echo "[OK] Local Ollama daemon reachable at http://127.0.0.1:11434"
  else
    echo "[..] Starting local Ollama daemon in background..."
    nohup ollama serve >/dev/null 2>&1 &
    sleep 2
  fi
  if "$PYTHON_BIN" -c "import json, urllib.request; d=json.loads(urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=2).read()); raise SystemExit(0 if any('gemma2:2b' in str(m.get('name','')) for m in d.get('models',[])) else 1)" >/dev/null 2>&1; then
    echo "[OK] Local LLM model 'gemma2:2b' ready offline."
  else
    echo "[WARN] 'gemma2:2b' not found in local Ollama store. Rule-based OCR extraction will be used offline."
  fi
else
  echo "[INFO] Ollama CLI not installed; offline deterministic plaque parser will be used for auto-fill."
fi

if [ "$RUN_TESTS" -eq 1 ]; then
  echo "[..] Running JS syntax check, TypeScript lint, and Django test suite..."
  for jsfile in "$ROOT_DIR"/archive/static/archive/js/*.js; do
    node --check "$jsfile"
  done
  npm run lint
  "$PYTHON_BIN" manage.py test archive -v 2
fi

chmod +x "$ROOT_DIR/run.sh" "$ROOT_DIR/scripts/prepare_offline_bundle.sh" 2>/dev/null || true

echo "============================================================"
echo " Installation complete! Everything is verified offline."
echo " Run the server anytime with: ./run.sh"
echo " Or open kiosk mode with:      ./run.sh --kiosk"
echo "============================================================"

if [ "$RUN_AFTER" -eq 1 ]; then
  if [ "$KIOSK_MODE" -eq 1 ]; then
    exec "$ROOT_DIR/run.sh" --kiosk
  else
    exec "$ROOT_DIR/run.sh"
  fi
fi
