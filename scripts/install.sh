#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

cd "${PROJECT_DIR}"
mkdir -p logs

python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

if ! command -v terminal-notifier >/dev/null 2>&1; then
  echo "terminal-notifier is missing."
  echo "Install it with: brew install terminal-notifier if you want terminal fallback mode."
else
  echo "terminal-notifier found."
fi

if [[ ! -f ".env" ]]; then
  cp .env.example .env
  echo "Created .env from .env.example."
else
  echo ".env already exists; leaving it unchanged."
fi

chmod +x scripts/run.sh scripts/build-macos-helper.sh scripts/run-macos-helper.sh scripts/tgs-to-svg.py

echo
echo "Next steps:"
echo "1. Edit .env and add TELEGRAM_API_ID and TELEGRAM_API_HASH."
echo "2. If this is the first login, run: source .venv/bin/activate && python notifier.py"
echo "3. After login succeeds, stop that process with Ctrl-C."
echo "4. Run: ./scripts/build-macos-helper.sh && ./scripts/run-macos-helper.sh"
