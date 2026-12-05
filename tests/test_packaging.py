"""
Checks that the app's self-test works and that the build scripts, installer definitions and
release workflow agree on versions and file names (the builds themselves run in CI).
"""
import os
import re
import struct
from pathlib import Path

import pytest
import yaml

import main
from backend.version import __version__

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "packaging" / "icons"

EXPECTED_ASSETS = [
    "WolfCode-{v}-x64-setup.exe",
    "WolfCode-{v}-x64.msi",
    "WolfCode-{v}-aarch64.dmg",
    "WolfCode-{v}-x64.dmg",
    "WolfCode-{v}-amd64.AppImage",
    "WolfCode-{v}-amd64.deb",
    "WolfCode-{v}-x86_64.rpm",
]


# ---------- self-test ----------

@pytest.fixture
def restore_appdata():
    old = os.environ.get("APPDATA")
    yield
    if old is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = old


def test_self_test_passes_from_source(tmp_path, restore_appdata):
    report = tmp_path / "report.txt"
    assert main.self_test(str(report), check_gui=False) == 0
    assert "self-test: OK" in report.read_text(encoding="utf-8")


def test_self_test_reports_missing_ui_files(tmp_path, monkeypatch, restore_appdata):
    monkeypatch.setattr(main, "get_resource_path", lambda rel: str(tmp_path / rel))
    report = tmp_path / "report.txt"
    assert main.self_test(str(report), check_gui=False) == 1
    text = report.read_text(encoding="utf-8")
    assert "FAILED" in text and "Web/index.html" in text


def test_every_platform_has_a_gui_backend():
    for platform in ("win32", "darwin", "linux"):
        assert main.GUI_BY_PLATFORM[platform]
        assert main.SELF_TEST_MODULES[platform]


# ---------- versions & names ----------

def test_changelog_has_current_version():
    assert re.search(rf"^## \[{re.escape(__version__)}\]", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)


def test_build_scripts_produce_the_release_asset_names():
    scripts = "".join((ROOT / "scripts" / n).read_text(encoding="utf-8")
                      for n in ("build.ps1", "build_macos.sh", "build_linux.sh"))
    iss = (ROOT / "packaging" / "WolfCode.iss").read_text(encoding="utf-8")
    produced = scripts + iss
    patterns = {
        "x64-setup.exe": "WolfCode-{#AppVersion}-x64-setup",
        "x64.msi": "WolfCode-$Version-x64.msi",
        ".dmg": "WolfCode-${VERSION}-${LABEL}.dmg",
        ".AppImage": "WolfCode-${VERSION}-amd64.AppImage",
        ".deb": "WolfCode-${VERSION}-amd64.deb",
        ".rpm": "WolfCode-${VERSION}-x86_64.rpm",
    }
    for kind, pattern in patterns.items():
        assert pattern in produced, f"build scripts no longer produce the {kind} name {pattern}"


def test_release_workflow_publishes_every_asset():
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    for name in EXPECTED_ASSETS:
        assert name.replace("{v}", "$v") in release, f"release.yml doesn't check/publish {name}"


def test_workflows_are_valid_yaml():
    for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
        data = yaml.safe_load(wf.read_text(encoding="utf-8"))
        assert data.get("jobs"), f"{wf.name} has no jobs"


def test_build_workflow_covers_all_platforms():
    build = yaml.safe_load((ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8"))
    jobs = build["jobs"]
    assert set(jobs) == {"windows", "macos", "linux"}
    labels = {m["label"] for m in jobs["macos"]["strategy"]["matrix"]["include"]}
    assert labels == {"aarch64", "x64"}
    for job in jobs.values():
        steps = " ".join(str(s.get("run", "")) for s in job["steps"])
        assert "check_" in steps, "every platform job must run its check script"


def test_installer_ids_are_fixed_guids():
    # Changing these breaks upgrades from older versions.
    assert "63D37085-7DF2-44C9-AA12-8004A641BC10" in (ROOT / "packaging" / "WolfCode.wxs").read_text(encoding="utf-8")
    assert "1154058D-5C81-432B-830A-86D0AF53B6D3" in (ROOT / "packaging" / "WolfCode.iss").read_text(encoding="utf-8")


# ---------- icons ----------

def test_icons_are_valid():
    png = (ICONS / "wolfcode.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", png[16:24]) == (512, 512)

    ico = (ICONS / "wolfcode.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", ico[:6])
    assert (reserved, kind) == (0, 1) and count >= 5

    icns = (ICONS / "wolfcode.icns").read_bytes()
    assert icns[:4] == b"icns" and struct.unpack(">I", icns[4:8])[0] == len(icns)
    for kind in (b"icp4", b"icp5", b"ic07", b"ic08", b"ic09"):  # 16, 32, 128, 256, 512 px
        assert kind in icns

    assert (ICONS / "wolfcode-256.png").exists()
    # the app's favicon is the same icon
    assert (ROOT / "frontend" / "public" / "logo.png").read_bytes() == (ICONS / "wolfcode-256.png").read_bytes()


def test_logo_in_the_app_matches_the_generator():
    """Logo.tsx draws the same W and claw marks as the icons (both from scripts/make_icons.py)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("make_icons", ROOT / "scripts" / "make_icons.py")
    icons = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(icons)
    logo = (ROOT / "frontend" / "src" / "components" / "Logo.tsx").read_text(encoding="utf-8")
    assert icons.path_data(icons.W) in logo
    for claw in icons.CLAWS:
        assert icons.path_data(claw) in logo
    assert icons.path_data(icons.W) in (ICONS / "wolfcode.svg").read_text(encoding="utf-8")


# ---------- license and installer artwork ----------

def test_license_is_mit():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License") and "Dax Patel" in text
    assert (ROOT / "THIRD_PARTY_NOTICES.md").exists()


def test_installers_show_and_ship_the_license():
    iss = (ROOT / "packaging" / "WolfCode.iss").read_text(encoding="utf-8")
    assert re.search(r"^LicenseFile=\.\.\\LICENSE$", iss, re.M), "setup.exe has no license page"
    wxs = (ROOT / "packaging" / "WolfCode.wxs").read_text(encoding="utf-8")
    assert 'Id="WixUI_InstallDir"' in wxs and 'Id="WixUILicenseRtf"' in wxs, "the .msi has no license page"
    build = (ROOT / "scripts" / "build.ps1").read_text(encoding="utf-8")
    assert "WixToolset.UI.wixext" in build and "license_rtf.py" in build
    for script in ("build.ps1", "build_macos.sh", "build_linux.sh"):
        text = (ROOT / "scripts" / script).read_text(encoding="utf-8")
        assert "LICENSE" in text and "THIRD_PARTY_NOTICES.md" in text, f"{script} doesn't ship the license"
    assert '--license "MIT AND GPL-3.0-only"' in (ROOT / "scripts" / "build_linux.sh").read_text(encoding="utf-8")


def test_license_rtf_for_the_msi(tmp_path):
    import subprocess
    import sys
    out = tmp_path / "License.rtf"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "license_rtf.py"), str(out)], check=True)
    rtf = out.read_text(encoding="ascii")
    assert rtf.startswith("{\\rtf1") and rtf.rstrip().endswith("}")
    assert rtf.count("{") == rtf.count("}")
    assert "Permission is hereby granted" in rtf and "THE SOFTWARE IS PROVIDED" in rtf


def _bmp_size(path):
    data = path.read_bytes()
    assert data[:2] == b"BM", f"{path.name} is not a BMP"
    width, height = struct.unpack("<ii", data[18:26])
    bits = struct.unpack("<H", data[28:30])[0]
    assert bits == 24, f"{path.name} must be 24-bit for Inno Setup / WiX"
    return width, height


def test_installer_artwork_sizes():
    art = ROOT / "packaging" / "windows"
    expected = {"wizard-164.bmp": (164, 314), "wizard-328.bmp": (328, 628), "wizard-small-55.bmp": (55, 55),
                "wizard-small-110.bmp": (110, 110), "wix-banner.bmp": (493, 58), "wix-dialog.bmp": (493, 312)}
    for name, size in expected.items():
        assert _bmp_size(art / name) == size, name
    iss = (ROOT / "packaging" / "WolfCode.iss").read_text(encoding="utf-8")
    for name in ("wizard-164.bmp", "wizard-328.bmp", "wizard-small-55.bmp", "wizard-small-110.bmp"):
        assert name in iss


def test_release_can_be_started_by_hand():
    release = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
    triggers = release[True] if True in release else release["on"]  # PyYAML reads the key `on` as True
    assert "workflow_dispatch" in triggers and "push" in triggers
    assert triggers["workflow_dispatch"]["inputs"]["draft"]["type"] == "boolean"


def _data_lines(path):
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.strip() and not raw.lstrip().startswith("#"):
            lines.append(raw)
    return lines


def test_every_qt_system_library_has_a_deb_dependency():
    linux = ROOT / "packaging" / "linux"
    sonames = {line.strip() for line in _data_lines(linux / "qt-sonames.txt")}
    covered = set()
    for line in _data_lines(linux / "deb-depends.txt"):
        assert "#" in line, f"deb-depends.txt line has no soname comment: {line}"
        dep, comment = line.split("#", 1)
        assert dep.strip(), f"empty dependency: {line}"
        covered |= set(comment.split())
    assert sonames, "qt-sonames.txt is empty"
    assert not sonames - covered, f"no .deb dependency provides: {sorted(sonames - covered)}"
    assert not covered - sonames, f"deb-depends.txt lists unknown sonames: {sorted(covered - sonames)}"
    for must in ("libEGL.so.1", "libxcb-cursor.so.0", "libnss3.so", "libatomic.so.1"):
        assert must in sonames


def test_deb_alternatives_put_the_t64_package_first():
    # apt takes the first alternative it can satisfy. On Ubuntu 24.04 an old name such as
    # "libasound2" is a virtual package provided only by salsa-lib, so the t64 name must come first.
    lines = _data_lines(ROOT / "packaging" / "linux" / "deb-depends.txt")
    alternatives = [line.split("#", 1)[0] for line in lines if "|" in line.split("#", 1)[0]]
    assert alternatives, "expected t64 alternatives (e.g. libasound2t64 | libasound2)"
    for dep in alternatives:
        names = [n.strip() for n in dep.split("|")]
        assert names[0].endswith("t64"), f"put the t64 package first: {dep.strip()}"
        assert not names[-1].endswith("t64"), f"the last alternative must be the 22.04 name: {dep.strip()}"
    assert any(n.strip() == "libasound2t64" for dep in alternatives for n in dep.split("|"))


def test_desktop_entry():
    entry = (ROOT / "packaging" / "linux" / "wolf-code.desktop").read_text(encoding="utf-8")
    for line in ("Type=Application", "Exec=wolf-code", "Icon=wolf-code", "Terminal=false"):
        assert line in entry
