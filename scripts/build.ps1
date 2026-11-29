<#
.SYNOPSIS
    Builds Wolf Code for Windows x64: the app folder, a setup.exe and an .msi installer.

.DESCRIPTION
    Outputs (in dist\):
      WolfCode\                      app folder (what both installers install)
      WolfCode-<ver>-x64-setup.exe   installer for people (Inno Setup; per-user, no admin needed)
      WolfCode-<ver>-x64.msi         installer for managed deployments (WiX; per-machine)

    Needs Python 3.12 with requirements.txt + requirements-dev.txt, Node.js 22+ (for the UI), plus:
      Inno Setup 6.3+   choco install innosetup
      WiX v5            dotnet tool install --global wix --version 5.0.2
    Check the result with scripts\check_windows.ps1.

.EXAMPLE
    .\scripts\build.ps1
    .\scripts\build.ps1 -SkipInstallers
#>
param(
    [string]$Version = "",
    [switch]$SkipInstallers
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed with exit code $LASTEXITCODE" }
}

if (-not $Version) {
    $Version = (python -c "from backend.version import __version__; print(__version__)").Trim()
}
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Version must look like 0.1.0 (got '$Version')" }
$parts = $Version.Split('.')
Write-Host "Building Wolf Code $Version for Windows x64" -ForegroundColor Cyan

# --- Windows version resource (shown in the exe's Properties > Details) ---
New-Item -ItemType Directory -Force -Path build | Out-Null
$tuple = "$($parts[0]), $($parts[1]), $($parts[2]), 0"
$versionInfo = @"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($tuple), prodvers=($tuple), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Dax Patel'),
      StringStruct('FileDescription', 'Wolf Code'),
      StringStruct('FileVersion', '$Version'),
      StringStruct('InternalName', 'WolfCode'),
      StringStruct('LegalCopyright', 'Copyright (c) 2026 Dax Patel. MIT License.'),
      StringStruct('OriginalFilename', 'WolfCode.exe'),
      StringStruct('ProductName', 'Wolf Code'),
      StringStruct('ProductVersion', '$Version')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@
$versionFile = Join-Path $root "build\version_info.txt"
# No BOM: PyInstaller evaluates this file as Python.
[System.IO.File]::WriteAllText($versionFile, $versionInfo)

Remove-Item -Recurse -Force dist -ErrorAction SilentlyContinue

# --- UI (React + TypeScript, built into Web\) ---
Write-Host "`n[0/3] UI (frontend -> Web)" -ForegroundColor Cyan
Push-Location frontend
try {
    Invoke-Checked npm @("ci", "--no-audit", "--no-fund")
    Invoke-Checked npm @("run", "check")
} finally { Pop-Location }
if (-not (Test-Path "Web\index.html")) { throw "The UI build did not create Web\index.html" }

# --- App folder (PyInstaller). Only Web\ is bundled; API keys never are (they live in the user profile). ---
Write-Host "`n[1/3] App folder (dist\WolfCode)" -ForegroundColor Cyan
Invoke-Checked python @(
    "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
    "--name", "WolfCode",
    "--icon", "packaging\icons\wolfcode.ico",
    "--add-data", "Web;Web",
    "--version-file", $versionFile,
    "--exclude-module", "tkinter",
    "main.py"
)
$appDir = Join-Path $root "dist\WolfCode"
if (-not (Test-Path (Join-Path $appDir "WolfCode.exe"))) { throw "dist\WolfCode\WolfCode.exe was not created" }
# License files ship next to the exe, so both installers install them.
Copy-Item LICENSE (Join-Path $appDir "LICENSE.txt")
Copy-Item THIRD_PARTY_NOTICES.md $appDir

if ($SkipInstallers) {
    Write-Host "`nInstallers skipped (-SkipInstallers)" -ForegroundColor Yellow
    exit 0
}

# --- setup.exe (Inno Setup) ---
Write-Host "`n[2/3] x64-setup.exe (Inno Setup)" -ForegroundColor Cyan
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    $iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw "Inno Setup not found. Install it with: choco install innosetup" }
Invoke-Checked $iscc @("/Qp", "/DAppVersion=$Version", "packaging\WolfCode.iss")

# --- .msi (WiX) ---
Write-Host "`n[3/3] x64.msi (WiX)" -ForegroundColor Cyan
if (-not (Get-Command wix -ErrorAction SilentlyContinue)) {
    throw "WiX not found. Install it with: dotnet tool install --global wix --version 5.0.2"
}
# The wizard dialogs (welcome, license, install folder) come from WiX's UI extension.
Invoke-Checked wix @("extension", "add", "-g", "WixToolset.UI.wixext/5.0.2")
# The license page shows RTF only.
Invoke-Checked python @("scripts\license_rtf.py", "build\License.rtf")
Invoke-Checked wix @(
    "build", "packaging\WolfCode.wxs",
    "-arch", "x64",
    "-ext", "WixToolset.UI.wixext",
    "-d", "Version=$Version",
    "-d", "LicenseRtf=$root\build\License.rtf",
    "-d", "ArtDir=$root\packaging\windows",
    "-bindpath", "app=$appDir",
    "-bindpath", "icons=$root\packaging\icons",
    "-o", "dist\WolfCode-$Version-x64.msi"
)
Remove-Item -Force "dist\*.wixpdb" -ErrorAction SilentlyContinue

Write-Host "`nDone:" -ForegroundColor Green
Get-ChildItem dist -File | ForEach-Object { "  {0,-40} {1,8:N1} MB" -f $_.Name, ($_.Length / 1MB) }
