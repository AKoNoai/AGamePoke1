<#
.SYNOPSIS
    Safely repack, zipalign, and sign d:\PokeMew_Android into an installable APK,
    automatically excluding _asset_crypto/ and stale META-INF signature files.

.DESCRIPTION
    - Stores resources.arsc, lib/*.so, and assets/* uncompressed (ZIP_STORED) so
      AAsset_openFileDescriptor and Android 11+/15+ direct mmap work reliably.
    - Optionally exports your OWN signing cert to assets/official_cert.hex before packing.

.EXAMPLE
    .\scripts\repack_apk.ps1 `
        -Keystore "C:\keys\pokemew_release.jks" `
        -Alias "pokemew" `
        -BuildToolsDir "C:\Android\Sdk\build-tools\35.0.0" `
        -SyncOfficialCert
#>
[CmdletBinding()]
param(
    [string]$OutApk = "",
    [string]$BuildToolsDir = "",
    [string]$Keystore = "",
    [string]$Alias = "",
    [string]$KsPassFile = "",
    [switch]$PageSize16K,
    [switch]$SyncOfficialCert,
    [switch]$SkipSign
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir   = Split-Path -Parent $ScriptDir
$ApkDir    = Split-Path -Parent $RootDir
$DistDir   = Join-Path $RootDir "dist"
$ToolPy    = Join-Path $RootDir "tools\pmac_tool.py"

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

if (-not $OutApk) {
    $OutApk = Join-Path $DistDir "PokeMew_encrypted_signed.apk"
}
$rawApk     = Join-Path $DistDir "PokeMew_unsigned_raw.apk"
$alignedApk = Join-Path $DistDir "PokeMew_unsigned_aligned.apk"

function Find-BuildTool {
    param([string]$Name, [string]$HintDir)
    if ($HintDir) {
        foreach ($ext in @(".exe", ".bat", ".cmd", "")) {
            $p = Join-Path $HintDir ($Name + $ext)
            if (Test-Path $p) { return $p }
        }
    }
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }

    foreach ($sdk in @($env:ANDROID_HOME, $env:ANDROID_SDK_ROOT, "D:\Android\Sdk", "$env:LOCALAPPDATA\Android\Sdk", "C:\Android\Sdk")) {
        if ($sdk -and (Test-Path (Join-Path $sdk "build-tools"))) {
            $latest = Get-ChildItem (Join-Path $sdk "build-tools") -Directory |
                      Sort-Object Name -Descending | Select-Object -First 1
            if ($latest) {
                foreach ($ext in @(".exe", ".bat", ".cmd", "")) {
                    $p = Join-Path $latest.FullName ($Name + $ext)
                    if (Test-Path $p) { return $p }
                }
            }
        }
    }
    return $null
}

# Ensure JAVA_HOME points to an existing JDK so keytool / apksigner.bat succeed
if (-not ($env:JAVA_HOME -and (Test-Path (Join-Path $env:JAVA_HOME "bin\java.exe")))) {
    foreach ($jdkParent in @("C:\Program Files\Eclipse Adoptium", "C:\Program Files\Java", "C:\Program Files\Microsoft")) {
        if (Test-Path $jdkParent) {
            $jdkFound = Get-ChildItem -Path $jdkParent -Directory -ErrorAction SilentlyContinue |
                        Sort-Object Name -Descending |
                        Where-Object { Test-Path (Join-Path $_.FullName "bin\java.exe") } |
                        Select-Object -First 1
            if ($jdkFound) {
                $env:JAVA_HOME = $jdkFound.FullName
                $env:PATH = (Join-Path $jdkFound.FullName "bin") + ";" + $env:PATH
                break
            }
        }
    }
}

# Sanity check: libpm_asset.so present?
$pmSo = Join-Path $ApkDir "lib\arm64-v8a\libpm_asset.so"
if (-not (Test-Path $pmSo)) {
    Write-Warning "lib\arm64-v8a\libpm_asset.so is NOT present yet! Build it first with build_native.ps1 -InstallToApk."
}

# Optional: sync official_cert.hex with the user's OWN signing keystore certificate
if ($SyncOfficialCert) {
    if (-not $Keystore -or -not $Alias) {
        throw "-SyncOfficialCert requires -Keystore and -Alias."
    }
    $keytool = if ($env:JAVA_HOME -and (Test-Path "$env:JAVA_HOME\bin\keytool.exe")) {
        "$env:JAVA_HOME\bin\keytool.exe"
    } else {
        "keytool"
    }
    $tmpCer = Join-Path $DistDir "release_cert.der"
    Write-Host "[INFO] Exporting certificate from keystore '$Alias' ..."
    & $keytool -exportcert -keystore $Keystore -alias $Alias -file $tmpCer
    if ($LASTEXITCODE -ne 0) { throw "keytool -exportcert failed." }

    $certHex = Join-Path $ApkDir "assets\official_cert.hex"
    $certBackup = Join-Path $DistDir "official_cert.hex.bak"
    if ((Test-Path $certHex) -and -not (Test-Path $certBackup)) {
        Copy-Item -Path $certHex -Destination $certBackup
    }
    & python $ToolPy export-cert -c $tmpCer -o $certHex
    if ($LASTEXITCODE -ne 0) { throw "export-cert failed." }
    Remove-Item -Force $tmpCer -ErrorAction SilentlyContinue
}

# Pack APK via Python zipfile with explicit compression policy
Write-Host "[1/3] Packing APK from $ApkDir -> $rawApk ..." -ForegroundColor Cyan
$pyPack = @"
import os, sys, zipfile

apk_dir, out_apk = sys.argv[1], sys.argv[2]
stored_exts = {'.so', '.arsc', '.ogg', '.mp3', '.mp4', '.png', '.jpg', '.jpeg', '.webp', '.ttf', '.otf'}
sig_exts = {'.rsa', '.dsa', '.ec', '.sf'}

count = 0
with zipfile.ZipFile(out_apk, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
    for root, dirs, files in os.walk(apk_dir):
        dirs[:] = sorted(d for d in dirs if d not in {'_asset_crypto', '.git', '__pycache__'})
        for fn in sorted(files):
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, apk_dir).replace(os.sep, '/')
            if rel.startswith('_asset_crypto/'):
                continue
            low = rel.lower()
            if low == 'meta-inf/manifest.mf' or (low.startswith('meta-inf/') and os.path.splitext(low)[1] in sig_exts):
                continue
            ext = os.path.splitext(low)[1]
            # Keep resources.arsc, native libs, and assets/* STORED for mmap / AAsset_openFileDescriptor
            store = (low == 'resources.arsc') or low.startswith('assets/') or (ext in stored_exts)
            ctype = zipfile.ZIP_STORED if store else zipfile.ZIP_DEFLATED
            zf.write(full, rel, compress_type=ctype)
            count += 1
print(f'[OK] Packed {count} entries into {out_apk}')
"@
& python -c $pyPack $ApkDir $rawApk
if ($LASTEXITCODE -ne 0) { throw "APK zip packing failed." }

# Zipalign
$zipalign = Find-BuildTool -Name "zipalign" -HintDir $BuildToolsDir
if (-not $zipalign) {
    Write-Warning "zipalign not found. Raw unsigned APK is at: $rawApk"
    Write-Warning "Install Android SDK build-tools and re-run with -BuildToolsDir."
    exit 0
}

Write-Host "[2/3] Running zipalign ..." -ForegroundColor Cyan
if ($PageSize16K) {
    $zaArgs = @("-P", "16", "-f", "4", $rawApk, $alignedApk)
} else {
    $zaArgs = @("-p", "-f", "4", $rawApk, $alignedApk)
}
& $zipalign @zaArgs
if ($LASTEXITCODE -ne 0) { throw "zipalign failed." }

if ($SkipSign -or -not $Keystore) {
    Write-Host "[OK] Aligned unsigned APK ready: $alignedApk" -ForegroundColor Yellow
    if (-not $Keystore) {
        Write-Host "Pass -Keystore <path.jks> -Alias <alias> to sign with apksigner."
    }
    exit 0
}

# Sign with apksigner
$apksigner = Find-BuildTool -Name "apksigner" -HintDir $BuildToolsDir
if (-not $apksigner) {
    throw "apksigner not found. Pass -BuildToolsDir or add Android SDK build-tools to PATH."
}

Write-Host "[3/3] Signing APK with apksigner -> $OutApk ..." -ForegroundColor Cyan
$signArgs = @("sign", "--ks", $Keystore, "--out", $OutApk)
if ($Alias) {
    $signArgs += @("--ks-key-alias", $Alias)
}
if ($KsPassFile) {
    $signArgs += @("--ks-pass", "file:$KsPassFile")
}
$signArgs += $alignedApk
& $apksigner @signArgs
if ($LASTEXITCODE -ne 0) { throw "apksigner sign failed." }

& $apksigner verify --verbose $OutApk
if ($LASTEXITCODE -ne 0) { throw "apksigner verify failed." }

Write-Host "[DONE] Signed APK ready: $OutApk" -ForegroundColor Green
