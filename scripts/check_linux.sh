#!/usr/bin/env bash
# Checks the Linux packages:
#   AppImage: runs its self-test on this machine
#   .deb:     metadata + contents; installs with apt here (Ubuntu 22.04) and in a clean Ubuntu 24.04
#             container; self-test + ldd check of every bundled Qt binary; removes
#   .rpm:     metadata + contents; installs with dnf in a clean Fedora container;
#             self-test + ldd check; removes
# Needs sudo and docker.
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="${1:-$(python -c 'from backend.version import __version__; print(__version__)')}"
APPIMAGE="dist/WolfCode-${VERSION}-amd64.AppImage"
DEB="dist/WolfCode-${VERSION}-amd64.deb"
RPM="dist/WolfCode-${VERSION}-x86_64.rpm"
fail() { echo "CHECK FAILED: $*" >&2; exit 1; }
step() { echo; echo "=== $*"; }

# No display in CI: Qt only needs to load, not draw.
export QT_QPA_PLATFORM=offscreen

step "AppImage"
[ -f "$APPIMAGE" ] || fail "$APPIMAGE not found"
chmod +x "$APPIMAGE"
file "$APPIMAGE" | grep -q "ELF 64-bit.*x86-64" || fail "AppImage is not an x86_64 executable"
APPIMAGE_EXTRACT_AND_RUN=1 "./$APPIMAGE" --self-test /tmp/wolfcode-appimage.txt \
  || { cat /tmp/wolfcode-appimage.txt 2>/dev/null; fail "AppImage self-test failed"; }
cat /tmp/wolfcode-appimage.txt

step ".deb: metadata and contents"
[ -f "$DEB" ] || fail "$DEB not found"
dpkg-deb --info "$DEB"
[ "$(dpkg-deb --field "$DEB" Version)" = "${VERSION}-1" ] || fail "deb version is not ${VERSION}-1"
[ "$(dpkg-deb --field "$DEB" Architecture)" = "amd64" ] || fail "deb architecture is not amd64"
CONTENTS="$(dpkg-deb --contents "$DEB")"
for f in ./opt/wolf-code/WolfCode ./usr/bin/wolf-code ./usr/share/applications/wolf-code.desktop \
         ./usr/share/icons/hicolor/256x256/apps/wolf-code.png; do
  grep -q " $f" <<<"$CONTENTS" || fail "deb is missing $f"
done
desktop-file-validate packaging/linux/wolf-code.desktop

step ".deb: install on this machine (Ubuntu 22.04)"
sudo apt-get install -y "./$DEB"
wolf-code --self-test /tmp/wolfcode-deb.txt || { cat /tmp/wolfcode-deb.txt 2>/dev/null; fail ".deb self-test failed"; }
cat /tmp/wolfcode-deb.txt
sudo apt-get remove -y wolf-code
[ ! -e /opt/wolf-code/WolfCode ] || fail "apt remove left /opt/wolf-code behind"

step ".deb: install in a clean Ubuntu 24.04 container"
docker run --rm -e QT_QPA_PLATFORM=offscreen -e DEBIAN_FRONTEND=noninteractive \
  -v "$PWD/dist:/dist:ro" -v "$PWD/scripts:/scripts:ro" ubuntu:24.04 bash -euo pipefail -c "
    apt-get update -qq
    apt-get install -y -qq /dist/$(basename "$DEB") >/dev/null
    # The real ALSA, not salsa-lib (the only provider of the virtual libasound2 on 24.04).
    dpkg -s libasound2t64 >/dev/null || { echo 'libasound2t64 was not installed'; exit 1; }
    if dpkg -s liboss4-salsa-asound2 >/dev/null 2>&1; then echo 'apt chose salsa-lib for ALSA'; exit 1; fi
    wolf-code --self-test /tmp/report.txt || { cat /tmp/report.txt; exit 1; }
    cat /tmp/report.txt
    bash /scripts/linux_ldd_check.sh /opt/wolf-code
    apt-get remove -y -qq wolf-code >/dev/null
    test ! -e /opt/wolf-code/WolfCode
  " || fail ".deb install/self-test/ldd check in Ubuntu 24.04 failed"

step ".rpm: metadata and contents"
[ -f "$RPM" ] || fail "$RPM not found"
rpm -qpi "$RPM"
[ "$(rpm -qp --queryformat '%{VERSION}' "$RPM")" = "$VERSION" ] || fail "rpm version is not $VERSION"
[ "$(rpm -qp --queryformat '%{ARCH}' "$RPM")" = "x86_64" ] || fail "rpm architecture is not x86_64"
rpm -qpl "$RPM" | grep -qx /opt/wolf-code/WolfCode || fail "rpm is missing /opt/wolf-code/WolfCode"
echo "rpm requires:"; rpm -qpR "$RPM" | sed 's/^/  /'

step ".rpm: install in a clean Fedora container"
docker run --rm -e QT_QPA_PLATFORM=offscreen \
  -v "$PWD/dist:/dist:ro" -v "$PWD/scripts:/scripts:ro" fedora:latest bash -euo pipefail -c "
    dnf install -y -q /dist/$(basename "$RPM") findutils glibc-common
    wolf-code --self-test /tmp/report.txt || { cat /tmp/report.txt; exit 1; }
    cat /tmp/report.txt
    bash /scripts/linux_ldd_check.sh /opt/wolf-code
    dnf remove -y -q wolf-code
    test ! -e /opt/wolf-code/WolfCode
  " || fail ".rpm install/self-test/ldd check in Fedora failed"

echo
echo "All Linux checks passed."
