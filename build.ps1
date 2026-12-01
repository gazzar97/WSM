# Builds dist\SitecoreSwitcher.exe and, if Inno Setup 6 is installed, dist\SitecoreSwitcherSetup.exe
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

py -m pip install --quiet -r requirements.txt pyinstaller
py -m PyInstaller sitecore_switcher.spec --noconfirm --clean
Write-Host "Built dist\SitecoreSwitcher.exe" -ForegroundColor Green

$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($iscc) {
    & $iscc installer\SitecoreSwitcher.iss
    Write-Host "Built dist\SitecoreSwitcherSetup.exe" -ForegroundColor Green
} else {
    Write-Host "Inno Setup 6 not found - skipping installer (winget install JRSoftware.InnoSetup)" -ForegroundColor Yellow
}
