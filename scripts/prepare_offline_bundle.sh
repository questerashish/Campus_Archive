#!/usr/bin/env bash
# Run this script ONCE on a connected machine BEFORE copying this folder to an air-gapped kiosk.
# It populates `offline_wheels/` and `npm_cache/` so `./install.sh` works with zero network access.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "[..] Downloading Python wheels into offline_wheels/..."
mkdir -p "$ROOT_DIR/offline_wheels"
python3 -m pip download -r "$ROOT_DIR/requirements.txt" -d "$ROOT_DIR/offline_wheels"

echo "[..] Warming local npm_cache/..."
mkdir -p "$ROOT_DIR/npm_cache"
npm ci --cache "$ROOT_DIR/npm_cache" --prefer-offline

echo "[OK] Offline wheel & npm cache ready."
echo "     Note: Also ensure 'ollama pull gemma2:2b' has been run and copy ~/.ollama if deploying to a new air-gapped host."
