#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "============================================================"
echo "  Twitter & Instagram Downloader - Mac App & DMG Builder"
echo "============================================================"
echo ""

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed on this Mac."
  echo "Opening https://www.python.org/downloads/ in your browser..."
  open "https://www.python.org/downloads/" || true
  echo ""
  echo "Install Python 3 from the link above, then double-click this file again."
  read -r -p "Press Enter to close..." _
  exit 1
fi

if ! python3 -c "import tkinter" >/dev/null 2>&1; then
  echo "Your Python installation is missing Tkinter (needed for the app window)."
  echo "If you use Homebrew, run:  brew install python-tk"
  echo "Or install Python from:   https://www.python.org/downloads/"
  open "https://www.python.org/downloads/" || true
  read -r -p "Press Enter to close..." _
  exit 1
fi

echo "[1/3] Setting up virtual environment..."
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
# shellcheck source=/dev/null
source .venv/bin/activate

echo "[2/3] Installing required packages (this takes ~1-2 minutes the first time)..."
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements.txt

echo "[3/3] Building .app and .dmg..."
python3 build_mac.py

echo ""
echo "Done! Your installer is ready in the dist/ folder."
if [ -f "dist/TwitterAndInstagramDownloader.dmg" ]; then
  open -R "dist/TwitterAndInstagramDownloader.dmg"
  open "dist/TwitterAndInstagramDownloader.dmg"
elif [ -d "dist/TwitterAndInstagramDownloader.app" ]; then
  open -R "dist/TwitterAndInstagramDownloader.app"
fi

echo ""
echo "Drag TwitterAndInstagramDownloader into Applications to install it."
read -r -p "Press Enter to close..." _
