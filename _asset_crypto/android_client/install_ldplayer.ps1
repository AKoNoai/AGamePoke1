<#
.SYNOPSIS
    Install MyPokeMew_Client_signed.apk to a running LDPlayer / Android device via adb,
    configure adb reverse tcp:8000 tcp:8000, and launch com.mygame.pokemew.
#>
[CmdletBinding()]
param(
    [string]$AdbPath = "",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"

$ClientDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ApkPath   = Join-Path $ClientDir "dist\MyPokeMew_Client_signed.apk"
if (-not (Test-Path $ApkPath)) {
    throw "APK not found at $ApkPath. Run .\build_apk.ps1 first."
}

function Find-Adb {
    param([string]$Hint)
    if ($Hint -and (Test-Path $Hint)) { return (Resolve-Path $Hint).Path }
    $cmd = Get-Command adb -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @(
        "C:\LDPlayer\LDPlayer9\adb.exe",
        "D:\LDPlayer\LDPlayer9\adb.exe",
        "D:\LDPlayer9\adb.exe",
        "D:\Android\Sdk\platform-tools\adb.exe",
        "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
    )) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

$adb = Find-Adb -Hint $AdbPath
if (-not $adb) {
    throw "adb.exe not found. Start LDPlayer 9 or pass -AdbPath."
}

Write-Host "[INFO] Using adb: $adb" -ForegroundColor Cyan
$devs = & $adb devices
Write-Host ($devs -join "`n")
$online = $devs | Select-String -Pattern "\tdevice$"
if (-not $online) {
    Write-Host "[WARN] No online Android device/LDPlayer found. Start LDPlayer 9 and re-run." -ForegroundColor Yellow
    exit 0
}

Write-Host "[1/3] Installing $ApkPath..." -ForegroundColor Cyan
& $adb install -r $ApkPath
if ($LASTEXITCODE -ne 0) { throw "adb install failed" }

Write-Host "[2/3] Setting adb reverse tcp:$Port tcp:$Port (so http://127.0.0.1:$Port works inside LDPlayer)..." -ForegroundColor Cyan
& $adb reverse "tcp:$Port" "tcp:$Port"

Write-Host "[3/3] Launching com.mygame.pokemew/.MainActivity..." -ForegroundColor Cyan
& $adb shell am start -n "com.mygame.pokemew/.MainActivity"
Write-Host "[OK] Installed & launched PokeMew World on device!" -ForegroundColor Green
