#!/usr/bin/env bash
# MCTE Digital Archive — Offline Launcher (macOS / Linux)
# Starts local Ollama (if installed), applies any pending local SQLite migrations,
# launches Django 5.1.9 (127.0.0.1:8001) + Express Gateway (0.0.0.0:3000),
# and optionally opens Chromium/Chrome in fullscreen --kiosk mode.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

KIOSK_MODE=0
PORT="${PORT:-3000}"

for arg in "$@"; do
  case "$arg" in
    --kiosk) KIOSK_MODE=1 ;;
    -h|--help)
      echo "Usage: ./run.sh [--kiosk]"
      exit 0
      ;;
  esac
done

if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

# Ensure local Ollama daemon is running offline if installed
if command -v ollama >/dev/null 2>&1; then
  if ! python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=1)" >/dev/null 2>&1; then
    echo "[..] Starting local Ollama daemon..."
    nohup ollama serve >/dev/null 2>&1 &
    sleep 1
  fi
fi

# Open browser in fullscreen kiosk mode in background once port 3000 responds
if [ "$KIOSK_MODE" -eq 1 ]; then
  (
    for _ in $(seq 1 30); do
      if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${PORT}/api/v1/health', timeout=1)" >/dev/null 2>&1; then
        URL="http://127.0.0.1:${PORT}"
        if command -v google-chrome >/dev/null 2>&1; then
          google-chrome --kiosk "$URL" >/dev/null 2>&1 &
        elif command -v chromium >/dev/null 2>&1; then
          chromium --kiosk "$URL" >/dev/null 2>&1 &
        elif [ -d "/Applications/Google Chrome.app" ]; then
          open -a "Google Chrome" --args --kiosk "$URL" >/dev/null 2>&1 &
        elif command -v open >/dev/null 2>&1; then
          open "$URL" >/dev/null 2>&1 &
        elif command -v xdg-open >/dev/null 2>&1; then
          xdg-open "$URL" >/dev/null 2>&1 &
        fi
        break
      fi
      sleep 1
    done
  ) &
fi

echo "Starting MCTE Digital Archive on http://localhost:${PORT} ..."
exec npm run dev
