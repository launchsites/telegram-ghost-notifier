#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
APP_NAME="Telegram Ghost Notifier"
EXECUTABLE_NAME="TelegramGhostNotifier"
BUILD_DIR="${PROJECT_DIR}/macos/build"
APP_DIR="${BUILD_DIR}/${APP_NAME}.app"

cd "${PROJECT_DIR}"

rm -rf "${APP_DIR}"
mkdir -p "${APP_DIR}/Contents/MacOS" "${APP_DIR}/Contents/Resources"

swiftc \
  macos/TelegramGhostNotifier.swift \
  -o "${APP_DIR}/Contents/MacOS/${EXECUTABLE_NAME}" \
  -framework AppKit \
  -framework Foundation \
  -framework UserNotifications

cp macos/Info.plist "${APP_DIR}/Contents/Info.plist"
cp assets/AppIcon.icns "${APP_DIR}/Contents/Resources/AppIcon.icns"

if [[ -f "assets/telegram.tgs" ]]; then
  python3 scripts/tgs-to-svg.py assets/telegram.tgs "${APP_DIR}/Contents/Resources/MenuBarIcon.svg"
  if command -v magick >/dev/null 2>&1; then
    magick -background none "${APP_DIR}/Contents/Resources/MenuBarIcon.svg" -resize 64x64 "${APP_DIR}/Contents/Resources/MenuBarIcon.png"
  fi
elif [[ -f "assets/telegram.svg" ]]; then
  if command -v magick >/dev/null 2>&1; then
    magick -background none assets/telegram.svg -resize 64x64 "${APP_DIR}/Contents/Resources/MenuBarIcon.png"
  else
    TMP_ICON_DIR="$(mktemp -d)"
    if qlmanage -t -s 64 -o "${TMP_ICON_DIR}" assets/telegram.svg >/dev/null 2>&1; then
      PREVIEW_FILE="$(find "${TMP_ICON_DIR}" -type f \( -iname '*.png' -o -iname '*.jpg' \) | head -n 1)"
      if [[ -n "${PREVIEW_FILE}" ]]; then
        sips -s format png "${PREVIEW_FILE}" --out "${APP_DIR}/Contents/Resources/MenuBarIcon.png" >/dev/null
      fi
    fi
    rm -rf "${TMP_ICON_DIR}"
  fi
fi

codesign --force --deep --sign - "${APP_DIR}" >/dev/null

echo "Built: ${APP_DIR}"
