#!/usr/bin/env bash
# Builds Wolf Code for Linux x86_64:
#   dist/WolfCode-<ver>-amd64.AppImage
#   dist/WolfCode-<ver>-amd64.deb     (Debian/Ubuntu)
#   dist/WolfCode-<ver>-x86_64.rpm    (Fedora/RHEL/openSUSE)
#
# Needs Python 3.12 with requirements.txt + requirements-linux.txt + requirements-dev.txt, Node.js 22+,
# plus fpm (gem install fpm), rpm, and the Qt runtime libraries (see .github/workflows/build.yml).
# Build on the oldest distro you want to support (CI uses Ubuntu 22.04).
# Check the result with scripts/check_linux.sh.
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="${1:-$(python -c 'from backend.version import __version__; print(__version__)')}"
echo "Building Wolf Code ${VERSION} for Linux x86_64"

rm -rf dist build/WolfCode build/AppDir build/pkgroot
echo "Building the UI (frontend -> Web)"
(cd frontend && npm ci --no-audit --no-fund && npm run check)
[ -f Web/index.html ] || { echo "The UI build did not create Web/index.html"; exit 1; }
python -m PyInstaller --noconfirm --clean --windowed \
  --name WolfCode \
  --add-data "Web:Web" \
  --exclude-module tkinter \
  main.py
[ -x dist/WolfCode/WolfCode ] || { echo "dist/WolfCode/WolfCode was not created"; exit 1; }

# PyInstaller also copies some of the *build machine's* system libraries (e.g. Mesa's libgbm) into
# the bundle. Those are tied to that machine's graphics stack and pull in libraries the bundle
# doesn't carry (libgbm -> libwayland-server), so they break on other distros. Remove every bundled
# copy of a library the packages declare as a system dependency (qt-sonames.txt), plus Wayland and
# Mesa internals, so the app always uses the user's own, matching system libraries.
INTERNAL=dist/WolfCode/_internal
mapfile -t SYSTEM_LIBS < <(sed -e 's/#.*//' -e '/^[[:space:]]*$/d' packaging/linux/qt-sonames.txt | xargs -n1)
pruned=0
while IFS= read -r -d '' f; do
  name="$(basename "$f")"
  remove=0
  for lib in "${SYSTEM_LIBS[@]}"; do
    [ "$name" = "$lib" ] && remove=1 && break
  done
  case "$name" in libwayland-*.so*|libglapi.so*|libgbm.so*|libdrm.so*|libEGL*.so*|libGL*.so*) remove=1 ;; esac
  # Kerberos comes as one set: the system's libgssapi_krb5 (a declared dependency) must load the
  # system's own libkrb5 & co. Bundled copies from the build machine are older and break it
  # ("undefined symbol: k5_sname_compare" on Ubuntu 24.04). libgssapi-krb5-2 / krb5-libs install them.
  case "$name" in libkrb5.so*|libkrb5support.so*|libk5crypto.so*|libcom_err.so*|libkeyutils.so*) remove=1 ;; esac
  if [ "$remove" = 1 ]; then
    echo "  using system copy instead of bundled ${f#"$INTERNAL"/}"
    rm -f "$f"
    pruned=$((pruned + 1))
  fi
done < <(find "$INTERNAL" -path "$INTERNAL/PyQt6/Qt6" -prune -o \( -type f -o -type l \) -name 'lib*.so*' -print0)
echo "Removed $pruned bundled system libraries"
cp LICENSE dist/WolfCode/LICENSE.txt
cp THIRD_PARTY_NOTICES.md dist/WolfCode/

# ---------- .deb and .rpm: /opt/wolf-code + /usr/bin/wolf-code + menu entry ----------
ROOT=build/pkgroot
mkdir -p "$ROOT/opt" "$ROOT/usr/bin" "$ROOT/usr/share/applications" "$ROOT/usr/share/icons/hicolor/256x256/apps"
cp -a dist/WolfCode "$ROOT/opt/wolf-code"
ln -s /opt/wolf-code/WolfCode "$ROOT/usr/bin/wolf-code"
cp packaging/linux/wolf-code.desktop "$ROOT/usr/share/applications/wolf-code.desktop"
cp packaging/icons/wolfcode-256.png "$ROOT/usr/share/icons/hicolor/256x256/apps/wolf-code.png"
# Where Debian and Fedora look for a package's license.
mkdir -p "$ROOT/usr/share/doc/wolf-code" "$ROOT/usr/share/licenses/wolf-code"
cp LICENSE "$ROOT/usr/share/doc/wolf-code/copyright"
cp LICENSE "$ROOT/usr/share/licenses/wolf-code/LICENSE"
cp THIRD_PARTY_NOTICES.md "$ROOT/usr/share/doc/wolf-code/"

FPM_COMMON=(
  -s dir -C "$ROOT" -n wolf-code -v "$VERSION" --iteration 1
  --maintainer "Dax Patel <pateldax23056@gmail.com>"
  --vendor "Dax Patel"
  --license "MIT AND GPL-3.0-only"  # SPDX: our code is MIT; the bundled PyQt6 is GPL v3
  --url "https://github.com/daxpatel235/Wolf-Code"
  --description "Wolf Code - finds and fixes bugs with local LLMs, checks fixes against your tests"
  --category devel
)

# Runtime libraries for the bundled Qt WebEngine (Qt itself is inside /opt/wolf-code).
# .deb: package names from deb-depends.txt. .rpm: the sonames themselves, e.g. libEGL.so.1()(64bit),
# which Fedora, RHEL and openSUSE all resolve regardless of how they name their packages.
deb_args=()
while IFS= read -r line; do
  dep="${line%%#*}"; dep="$(echo "$dep" | xargs)"
  [ -n "$dep" ] && deb_args+=(-d "$dep")
done < packaging/linux/deb-depends.txt
rpm_args=()
while IFS= read -r line; do
  soname="$(echo "${line%%#*}" | xargs)"
  [ -n "$soname" ] && rpm_args+=(-d "${soname}()(64bit)")
done < packaging/linux/qt-sonames.txt
echo "deb dependencies: $(( ${#deb_args[@]} / 2 )), rpm dependencies: $(( ${#rpm_args[@]} / 2 ))"

fpm "${FPM_COMMON[@]}" -t deb -a amd64 "${deb_args[@]}" -p "dist/WolfCode-${VERSION}-amd64.deb" .
fpm "${FPM_COMMON[@]}" -t rpm -a x86_64 "${rpm_args[@]}" --rpm-os linux -p "dist/WolfCode-${VERSION}-x86_64.rpm" .

# ---------- AppImage ----------
APPDIR=build/AppDir
mkdir -p "$APPDIR/usr/lib"
cp -a dist/WolfCode "$APPDIR/usr/lib/wolf-code"
cp packaging/linux/wolf-code.desktop "$APPDIR/wolf-code.desktop"
cp packaging/icons/wolfcode-256.png "$APPDIR/wolf-code.png"
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/wolf-code/WolfCode" "$@"
EOF
chmod +x "$APPDIR/AppRun"

TOOL=build/appimagetool-x86_64.AppImage
if [ ! -x "$TOOL" ]; then
  curl -fsSL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi
# Run appimagetool without FUSE (not available in CI containers).
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" --no-appstream "$APPDIR" "dist/WolfCode-${VERSION}-amd64.AppImage"

ls -lh dist
