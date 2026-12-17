param(
    [switch]$SkipPyInstaller,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$WinDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $WinDir

$updateCheckPath = Join-Path $WinDir "update_check.py"
$versionLine = Select-String -Path $updateCheckPath -Pattern "CURRENT\s*=\s*'([^']+)'" | Select-Object -First 1
if (-not $versionLine) {
    throw "Failed to read CURRENT version from update_check.py"
}
$Version = $versionLine.Matches[0].Groups[1].Value
Write-Host "Building BongoParty Windows release v$Version..."

if (-not $SkipPyInstaller) {
    if (-not (Test-Path "party_worker.exe") -or -not (Test-Path "sprite_worker.exe")) {
        throw "party_worker.exe and sprite_worker.exe must be present in $WinDir before running PyInstaller."
    }
    python -m PyInstaller --noconfirm BongoPartyConstructor.spec
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed with exit code $LASTEXITCODE"
    }
}

$distAppDir = Join-Path $WinDir "dist\BongoParty"
$exePath = Join-Path $distAppDir "BongoParty.exe"
if (-not (Test-Path $exePath)) {
    throw "Built app not found at $exePath"
}

# Portable ZIP must never include installed.flag so it stays in portable mode.
$strayFlag = Join-Path $distAppDir "installed.flag"
if (Test-Path $strayFlag) {
    Remove-Item $strayFlag -Force
}

$zipPath = Join-Path $WinDir "dist\BongoParty-Windows-x64.zip"
if (Test-Path $zipPath) {
    Remove-Item $zipPath -Force
}
Compress-Archive -Path $distAppDir -DestinationPath $zipPath -CompressionLevel Optimal
Write-Host "Created portable archive: $zipPath"

if ($SkipInstaller) {
    exit 0
}

$iscc = $null
$cmd = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
if ($cmd) {
    $iscc = $cmd.Source
} else {
    foreach ($candidate in @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )) {
        if (Test-Path $candidate) {
            $iscc = $candidate
            break
        }
    }
}

if (-not $iscc) {
    Write-Warning "Inno Setup 6 (ISCC.exe) not found. Install it (e.g., winget install JRSoftware.InnoSetup) to build BongoParty-Setup-x64.exe."
    exit 0
}

& $iscc "/DMyAppVersion=$Version" (Join-Path $WinDir "installer.iss")
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup compilation failed with exit code $LASTEXITCODE"
}

$setupPath = Join-Path $WinDir "dist\BongoParty-Setup-x64.exe"
Write-Host "Created Windows installer: $setupPath"
