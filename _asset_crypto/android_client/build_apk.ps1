<#
.SYNOPSIS
    Build, zipalign (16 KB), sign, and verify the standalone MyPokeMew Android Client APK
    (com.mygame.pokemew) bundling dual-ABI libpm_client_crypto.so (arm64-v8a + x86_64).

.EXAMPLE
    .\build_apk.ps1
.EXAMPLE
    .\build_apk.ps1 -RebuildNative
#>
[CmdletBinding()]
param(
    [string]$SdkPath = "D:\Android\Sdk",
    [string]$BuildToolsVersion = "35.0.0",
    [string]$PlatformVersion = "android-35",
    [switch]$RebuildNative
)

$ErrorActionPreference = "Stop"

$ClientDir  = Split-Path -Parent $MyInvocation.MyCommand.Path
$CryptoRoot = Split-Path -Parent $ClientDir
$BuildDir   = Join-Path $ClientDir "build"
$DistDir    = Join-Path $ClientDir "dist"
$GenDir     = Join-Path $BuildDir "gen"
$ClassDir   = Join-Path $BuildDir "classes"
$DexDir     = Join-Path $BuildDir "dex"
$Keystore   = Join-Path $CryptoRoot "keys\pokemew_release.jks"
$KsPassFile = Join-Path $CryptoRoot "keys\keystore.pass.txt"
$VenvPy     = Join-Path $CryptoRoot "patch_admin\.venv\Scripts\python.exe"
$PyExe      = if (Test-Path $VenvPy) { $VenvPy } else { "python" }

# Ensure JAVA_HOME points to a valid JDK (Eclipse Adoptium JDK 21)
if (-not ($env:JAVA_HOME -and (Test-Path (Join-Path $env:JAVA_HOME "bin\javac.exe")))) {
    foreach ($jdkParent in @("C:\Program Files\Eclipse Adoptium", "C:\Program Files\Java", "C:\Program Files\Microsoft")) {
        if (Test-Path $jdkParent) {
            $jdkFound = Get-ChildItem -Path $jdkParent -Directory -ErrorAction SilentlyContinue |
                        Sort-Object Name -Descending |
                        Where-Object { Test-Path (Join-Path $_.FullName "bin\javac.exe") } |
                        Select-Object -First 1
            if ($jdkFound) {
                $env:JAVA_HOME = $jdkFound.FullName
                $env:PATH = (Join-Path $jdkFound.FullName "bin") + ";" + $env:PATH
                break
            }
        }
    }
}

$javac     = Join-Path $env:JAVA_HOME "bin\javac.exe"
$btDir     = Join-Path $SdkPath "build-tools\$BuildToolsVersion"
$aapt2     = Join-Path $btDir "aapt2.exe"
$d8        = Join-Path $btDir "d8.bat"
$zipalign  = Join-Path $btDir "zipalign.exe"
$apksigner = Join-Path $btDir "apksigner.bat"
$androidJar = Join-Path $SdkPath "platforms\$PlatformVersion\android.jar"

foreach ($req in @($javac, $aapt2, $d8, $zipalign, $apksigner, $androidJar, $Keystore, $KsPassFile)) {
    if (-not (Test-Path $req)) {
        throw "Required build dependency missing: $req"
    }
}

# 1. Ensure dual-ABI native libraries exist
$soArm64 = Join-Path $BuildDir "jniLibs\arm64-v8a\libpm_client_crypto.so"
$soX64   = Join-Path $BuildDir "jniLibs\x86_64\libpm_client_crypto.so"
if ($RebuildNative -or -not (Test-Path $soArm64) -or -not (Test-Path $soX64)) {
    & (Join-Path $ClientDir "scripts\build_native_client.ps1")
}

# Clean staging subdirectories
foreach ($d in @($GenDir, $ClassDir, $DexDir, $DistDir)) {
    if ($d -ne $DistDir -and (Test-Path $d)) {
        Remove-Item -Recurse -Force $d
    }
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}

$resZip     = Join-Path $BuildDir "res_compiled.zip"
$baseResApk = Join-Path $BuildDir "base_res.apk"
$unaligned  = Join-Path $BuildDir "unaligned.apk"
$aligned    = Join-Path $BuildDir "aligned.apk"
$finalApk   = Join-Path $DistDir  "MyPokeMew_Client_signed.apk"

# 2. Compile & link Android resources
Write-Host "[1/6] aapt2 compile resources..." -ForegroundColor Cyan
& $aapt2 compile --dir (Join-Path $ClientDir "res") -o $resZip
if ($LASTEXITCODE -ne 0) { throw "aapt2 compile failed" }

Write-Host "[2/6] aapt2 link resources & AndroidManifest.xml..." -ForegroundColor Cyan
& $aapt2 link `
    -I $androidJar `
    --manifest (Join-Path $ClientDir "AndroidManifest.xml") `
    --java $GenDir `
    --auto-add-overlay `
    -o $baseResApk `
    $resZip
if ($LASTEXITCODE -ne 0) { throw "aapt2 link failed" }

# 3. Compile Java sources
Write-Host "[3/6] javac compiling Java sources..." -ForegroundColor Cyan
$javaFiles = @(Get-ChildItem -Path (Join-Path $ClientDir "java"), $GenDir -Recurse -Filter "*.java" | ForEach-Object { $_.FullName })
& $javac --release 8 -encoding UTF-8 -Xlint:deprecation -classpath $androidJar -d $ClassDir @javaFiles
if ($LASTEXITCODE -ne 0) { throw "javac failed" }

# 4. Convert .class files to classes.dex via d8
Write-Host "[4/6] d8 building classes.dex (min-api 24)..." -ForegroundColor Cyan
$classFiles = @(Get-ChildItem -Path $ClassDir -Recurse -Filter "*.class" | ForEach-Object { $_.FullName })
& $d8 --release --min-api 24 --lib $androidJar --output $DexDir @classFiles
if ($LASTEXITCODE -ne 0) { throw "d8 failed" }

# 5. Assemble APK with ZIP_STORED for resources.arsc and native .so libs
Write-Host "[5/6] Assembling APK with dual-ABI libpm_client_crypto.so..." -ForegroundColor Cyan
$packCode = @'
import sys, zipfile
from pathlib import Path

base_apk = Path(sys.argv[1])
dex_file = Path(sys.argv[2])
so_arm64 = Path(sys.argv[3])
so_x64   = Path(sys.argv[4])
out_apk  = Path(sys.argv[5])

with zipfile.ZipFile(out_apk, "w") as zout:
    with zipfile.ZipFile(base_apk, "r") as zin:
        for info in zin.infolist():
            data = zin.read(info.filename)
            compress = zipfile.ZIP_STORED if info.filename == "resources.arsc" else zipfile.ZIP_DEFLATED
            zi = zipfile.ZipInfo(info.filename)
            zi.compress_type = compress
            zout.writestr(zi, data)

    zout.write(dex_file, "classes.dex", compress_type=zipfile.ZIP_DEFLATED)
    zout.write(so_arm64, "lib/arm64-v8a/libpm_client_crypto.so", compress_type=zipfile.ZIP_STORED)
    zout.write(so_x64,   "lib/x86_64/libpm_client_crypto.so",    compress_type=zipfile.ZIP_STORED)

print(f"Packed {out_apk} ({out_apk.stat().st_size} bytes)")
'@
$packCode | & $PyExe - $baseResApk (Join-Path $DexDir "classes.dex") $soArm64 $soX64 $unaligned
if ($LASTEXITCODE -ne 0) { throw "APK assembly failed" }

# 6. zipalign (16 KB page aligned) + apksigner sign & verify
Write-Host "[6/6] zipalign (-P 16) + apksigner sign & verify..." -ForegroundColor Cyan
& $zipalign -P 16 -f 4 $unaligned $aligned
if ($LASTEXITCODE -ne 0) { throw "zipalign failed" }

& $apksigner sign `
    --ks $Keystore `
    --ks-key-alias "pokemew" `
    --ks-pass "file:$KsPassFile" `
    --v1-signing-enabled true `
    --v2-signing-enabled true `
    --v3-signing-enabled true `
    --out $finalApk `
    $aligned
if ($LASTEXITCODE -ne 0) { throw "apksigner sign failed" }

& $apksigner verify --verbose $finalApk
if ($LASTEXITCODE -ne 0) { throw "apksigner verify failed" }

$sz = (Get-Item $finalApk).Length
Write-Host "`n[SUCCESS] Built & signed standalone APK: $finalApk ($sz bytes)" -ForegroundColor Green
