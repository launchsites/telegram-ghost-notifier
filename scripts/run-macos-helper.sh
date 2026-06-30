#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
APP_DIR="${PROJECT_DIR}/macos/build/Telegram Ghost Notifier.app"

if [[ ! -d "${APP_DIR}" ]]; then
  "${SCRIPT_DIR}/build-macos-helper.sh"
fi

open "${APP_DIR}"
