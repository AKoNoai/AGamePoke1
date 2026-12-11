<#
.SYNOPSIS
    Fast pull of downloaded PokeMew hot-update assets (DataAndroid/ + jpg/) from
    LDPlayer / rooted Android via `adb exec-out tar` stream (binary-safe, no temp space in emulator).

.EXAMPLE
    .\scripts\pull_assets_adb.ps1 -OutDir "D:\PokeMew_Assets_Original"
.EXAMPLE
    .\scripts\pull_assets_adb.ps1 -OutDir "D:\PokeMew_Assets_Original" -IncludeObb
#>
[CmdletBinding()]
param(
    [string]$OutDir = "D:\PokeMew_Assets_Original",
    [string]$Package = "com.thucungdoithu9gp.vn.play",
    [string]$UpdateVersion = "69.0.0",
    [string]$Serial = "",
    [string]$AdbPath = "",
    [switch]$IncludeObb,
    [switch]$StatusOnly
)

$ErrorActionPreference = "Stop"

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
    throw "adb.exe not found. Pass -AdbPath 'C:\LDPlayer\LDPlayer9\adb.exe'."
}

$adbArgs = @()
if ($Serial) { $adbArgs += @("-s", $Serial) }

$remoteUpdate = "/data/data/$Package/files/$Package/Update/$UpdateVersion"
$remoteExt    = "/sdcard/Android/data/$Package/files"

Write-Host "[INFO] adb           : $adb"
Write-Host "[INFO] Remote Update : $remoteUpdate"

$checkCmd = "su -c 'du -sh $remoteUpdate/DataAndroid $remoteUpdate/jpg 2>/dev/null; echo DA_COUNT=; find $remoteUpdate/DataAndroid -type f 2>/dev/null | wc -l; echo JPG_COUNT=; find $remoteUpdate/jpg -type f 2>/dev/null | wc -l'"
& $adb @adbArgs shell $checkCmd
if ($LASTEXITCODE -ne 0) {
    throw "adb shell failed. Make sure LDPlayer/device is running and Root permission is enabled."
}

if ($StatusOnly) {
    exit 0
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$remoteTar = "/sdcard/Download/_pm_update_pull.tar"
$localTar  = Join-Path $OutDir "_pm_update_pull.tar"

Write-Host "`n[1/2] Packing DataAndroid/ + jpg/ on device -> $remoteTar ..." -ForegroundColor Cyan
$tarCmd = "su -c 'rm -f $remoteTar && tar -cf $remoteTar -C $remoteUpdate DataAndroid jpg && ls -lh $remoteTar'"
& $adb @adbArgs shell $tarCmd
if ($LASTEXITCODE -ne 0) {
    throw "Failed creating tar archive on device (check free space on /sdcard)."
}

try {
    Write-Host "[INFO] Pulling $remoteTar -> $localTar ..."
    & $adb @adbArgs pull $remoteTar $localTar
    if ($LASTEXITCODE -ne 0) {
        throw "Failed pulling $remoteTar"
    }
} finally {
    & $adb @adbArgs shell "su -c 'rm -f $remoteTar'" | Out-Null
}

Write-Host "[INFO] Extracting $localTar -> $OutDir ..."
$pyExtract = @'
import os, sys, tarfile
from pathlib import Path

tar_path, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
out_resolved = out_dir.resolve()
out_resolved.mkdir(parents=True, exist_ok=True)

count = 0
total_bytes = 0
with tarfile.open(tar_path, mode="r:*") as tf:
    for member in tf:
        rel = member.name.lstrip("./")
        if not rel or rel == ".":
            continue
        dest = (out_resolved / rel).resolve()
        if not str(dest).startswith(str(out_resolved) + os.sep) and dest != out_resolved:
            raise RuntimeError(f"Blocked unsafe tar member path: {member.name}")
        if member.isdir():
            dest.mkdir(parents=True, exist_ok=True)
        elif member.isfile():
            dest.parent.mkdir(parents=True, exist_ok=True)
            src_f = tf.extractfile(member)
            if src_f is None:
                continue
            with open(dest, "wb") as dst_f:
                while True:
                    buf = src_f.read(1 << 20)
                    if not buf:
                        break
                    dst_f.write(buf)
            count += 1
            total_bytes += member.size
            if count % 1000 == 0:
                print(f"  extracted {count:,} files ({total_bytes/(1024**2):.1f} MB)...", flush=True)

da_cnt = sum(1 for _ in (out_resolved / "DataAndroid").rglob("*") if _.is_file()) if (out_resolved / "DataAndroid").exists() else 0
jpg_cnt = sum(1 for _ in (out_resolved / "jpg").rglob("*") if _.is_file()) if (out_resolved / "jpg").exists() else 0
print(f"[OK] Extracted {count:,} files ({total_bytes/(1024**2):.1f} MB) | DataAndroid={da_cnt:,}, jpg={jpg_cnt:,}")
if count < 10:
    raise RuntimeError(f"Suspiciously low file count extracted: {count}")
'@
$pyExtract | & python - $localTar $OutDir
if ($LASTEXITCODE -ne 0) { throw "Failed extracting $localTar." }
Remove-Item -Force -Path $localTar -ErrorAction SilentlyContinue

if ($IncludeObb) {
    $obbOut = Join-Path $OutDir "_obb"
    New-Item -ItemType Directory -Force -Path $obbOut | Out-Null
    Write-Host "`n[2/2] Pulling external .obb file(s) -> $obbOut ..." -ForegroundColor Cyan
    $obbList = (& $adb @adbArgs shell "ls $remoteExt/*.obb 2>/dev/null") -split "`r?`n" | Where-Object { $_.Trim() -ne "" }
    foreach ($remoteObb in $obbList) {
        $r = $remoteObb.Trim()
        Write-Host "  pulling $r ..."
        & $adb @adbArgs pull $r $obbOut
        if ($LASTEXITCODE -ne 0) { throw "Failed pulling $r" }
    }
} else {
    Write-Host "[2/2] Skipped .obb (pass -IncludeObb if you also want external expansion .obb)."
}

Write-Host "`n[DONE] Original assets saved to: $OutDir" -ForegroundColor Green
