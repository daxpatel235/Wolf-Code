#!/usr/bin/env bash
# Builds Wolf Code for macOS on the current Mac's architecture:
#   dist/WolfCode.app
#   dist/WolfCode-<ver>-aarch64.dmg   (Apple silicon)  or  dist/WolfCode-<ver>-x64.dmg  (Intel)
#
# Needs Python 3.12 with requirements.txt + requirements-dev.txt, and Node.js 22+ (for the UI).
# The app is ad-hoc signed (not notarized): on first launch users right-click > Open,
# or allow it in System Settings > Privacy & Security.
# Check the result with scripts/check_macos.sh.
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="${1:-$(python -c 'from backend.version import __version__; print(__version__)')}"
case "$(uname -m)" in
  arm64)  LABEL=aarch64 ;;
  x86_64) LABEL=x64 ;;
  *) echo "unsupported architecture $(uname -m)"; exit 1 ;;
esac
DMG="dist/WolfCode-${VERSION}-${LABEL}.dmg"
echo "Building Wolf Code ${VERSION} for macOS ${LABEL}"

rm -rf dist build/WolfCode
echo "Building the UI (frontend -> Web)"
(cd frontend && npm ci --no-audit --no-fund && npm run check)
[ -f Web/index.html ] || { echo "The UI build did not create Web/index.html"; exit 1; }
python -m PyInstaller --noconfirm --clean --windowed \
  --name WolfCode \
  --icon packaging/icons/wolfcode.icns \
  --osx-bundle-identifier com.daxpatel.wolfcode \
  --add-data "Web:Web" \
  --exclude-module tkinter \
  main.py

APP=dist/WolfCode.app
PLIST="$APP/Contents/Info.plist"
plutil -replace CFBundleName -string "Wolf Code" "$PLIST"
plutil -replace CFBundleDisplayName -string "Wolf Code" "$PLIST"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
plutil -replace NSHumanReadableCopyright -string "Copyright © 2026 Dax Patel. MIT License." "$PLIST"
plutil -replace NSHighResolutionCapable -bool true "$PLIST"
plutil -replace LSMinimumSystemVersion -string "11.0" "$PLIST"
cp LICENSE "$APP/Contents/Resources/LICENSE.txt"
cp THIRD_PARTY_NOTICES.md "$APP/Contents/Resources/"

# Editing the bundle invalidates PyInstaller's signature; re-sign ad hoc (required on Apple silicon).
codesign --force --deep --sign - "$APP"

echo "Creating ${DMG}"
STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
cp LICENSE "$STAGE/LICENSE.txt"  # shown next to the app when the .dmg opens
hdiutil create -volname "Wolf Code ${VERSION}" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
rm -rf "$STAGE"

ls -lh dist
