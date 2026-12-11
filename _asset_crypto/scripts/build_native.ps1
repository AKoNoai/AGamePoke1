<#
.SYNOPSIS
    Build libpm_asset.so (arm64-v8a) directly with Android NDK clang (no CMake/Ninja required).

.EXAMPLE
    .\build_native.ps1 -NdkPath "C:\Android\ndk\27.2.12479018" -Release -InstallToApk
.EXAMPLE
    .\build_native.ps1 -AllowDevKey
#>
[CmdletBinding()]
param(
    [string]$NdkPath = "",
    [int]$ApiLevel = 21,
    [string]$TargetLib = "libKRgTbxlWh.so",
    [switch]$Release,
    [switch]$AllowDevKey,
    [switch]$InstallToApk,
    [switch]$SilentLog
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir   = Split-Path -Parent $ScriptDir
$ApkDir    = Split-Path -Parent $RootDir
$NativeDir = Join-Path $RootDir "native"
$BuildDir  = Join-Path $RootDir "build\arm64-v8a"
$SymDir    = Join-Path $RootDir "build\symbols\arm64-v8a"
$KeyHeader = Join-Path $NativeDir "src\pmac_key_gen.h"

function Find-AndroidNdk {
    param([string]$Hint)
    if ($Hint -and (Test-Path $Hint)) { return (Resolve-Path $Hint).Path }

    foreach ($v in @("ANDROID_NDK_HOME", "ANDROID_NDK_ROOT", "NDK_HOME", "ANDROID_NDK")) {
        $val = [Environment]::GetEnvironmentVariable($v)
        if ($val -and (Test-Path $val)) { return (Resolve-Path $val).Path }
    }

    $candidates = @(
        "$env:LOCALAPPDATA\Android\Sdk\ndk",
        "$env:ANDROID_HOME\ndk",
        "$env:ANDROID_SDK_ROOT\ndk",
        "D:\Android\Sdk\ndk",
        "C:\Android\Sdk\ndk",
        "C:\Android\ndk",
        "C:\Tools\ndk",
        "D:\Android\ndk"
    )
    foreach ($parent in $candidates) {
        if ($parent -and (Test-Path $parent)) {
            $direct = Join-Path $parent "toolchains\llvm\prebuilt\windows-x86_64"
            if (Test-Path $direct) { return (Resolve-Path $parent).Path }
            $sub = Get-ChildItem -Path $parent -Directory -ErrorAction SilentlyContinue |
                   Sort-Object Name -Descending |
                   Select-Object -First 1
            if ($sub) {
                $tc = Join-Path $sub.FullName "toolchains\llvm\prebuilt\windows-x86_64"
                if (Test-Path $tc) { return $sub.FullName }
            }
        }
    }
    return $null
}

if (-not (Test-Path $KeyHeader)) {
    throw "Missing $KeyHeader. Run: python tools\pmac_tool.py gen-key"
}

$hdrText = Get-Content -Path $KeyHeader -Raw
if ($hdrText -match "#define\s+PMAC_IS_DEV_SAMPLE_KEY\s+1") {
    if ($Release -and -not $AllowDevKey) {
        throw "Refusing -Release build with placeholder DEV SAMPLE key! Run 'python tools\pmac_tool.py gen-key' first."
    }
    if (-not $AllowDevKey) {
        throw "DEV SAMPLE key is active in pmac_key_gen.h. Run 'python tools\pmac_tool.py gen-key' (or pass -AllowDevKey for local testing)."
    }
    Write-Warning "Building with DEV SAMPLE key (-AllowDevKey). Do NOT ship this .so to production!"
}

$ndk = Find-AndroidNdk -Hint $NdkPath
if (-not $ndk) {
    Write-Host "[ERROR] Android NDK not found." -ForegroundColor Red
    Write-Host "Install Android NDK r26+ (via Android Studio SDK Manager or developer.android.com/ndk/downloads)"
    Write-Host "and re-run with: .\scripts\build_native.ps1 -NdkPath 'C:\path\to\android-ndk-r27c'"
    exit 1
}

$tcBin = Join-Path $ndk "toolchains\llvm\prebuilt\windows-x86_64\bin"
$clang = Join-Path $tcBin "clang.exe"
if (Test-Path $clang) {
    $useTargetFlag = $true
} else {
    $clang = Join-Path $tcBin ("aarch64-linux-android{0}-clang.cmd" -f $ApiLevel)
    $useTargetFlag = $false
}
if (-not (Test-Path $clang)) {
    throw "NDK clang not found under $tcBin"
}

$stripTool = Join-Path $tcBin "llvm-strip.exe"
$readelf   = Join-Path $tcBin "llvm-readelf.exe"

New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null
New-Item -ItemType Directory -Force -Path $SymDir   | Out-Null

$sources = @(
    (Join-Path $NativeDir "src\chacha20_poly1305.c"),
    (Join-Path $NativeDir "src\pmac_container.c"),
    (Join-Path $NativeDir "src\elf_plt_hook.c"),
    (Join-Path $NativeDir "src\pmac_io_hooks.c"),
    (Join-Path $NativeDir "src\pmac_jni.c")
)

$outUnstripped = Join-Path $SymDir "libpm_asset.so"
$outFinal      = Join-Path $BuildDir "libpm_asset.so"

$argsList = @()
if ($useTargetFlag) {
    $argsList += "--target=aarch64-none-linux-android$ApiLevel"
}
$argsList += @(
    "-std=c11",
    "-shared",
    "-fPIC",
    "-O2",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-fvisibility=hidden",
    "-ffunction-sections",
    "-fdata-sections",
    "-I$(Join-Path $NativeDir 'include')",
    "-I$(Join-Path $NativeDir 'src')"
)
if ($TargetLib -and $TargetLib -ne "libKRgTbxlWh.so") {
    $argsList += ('-DPMAC_TARGET_LIB=\"{0}\"' -f $TargetLib)
}
if ($Release -or $SilentLog) {
    $argsList += "-DPMAC_SILENT_LOG=1"
}
if ($AllowDevKey) {
    $argsList += "-DPMAC_ALLOW_DEV_KEY=1"
}
if (-not $Release) {
    $argsList += "-g"
}

$argsList += $sources
$argsList += @(
    "-Wl,--gc-sections",
    "-Wl,--exclude-libs,ALL",
    "-Wl,-z,relro",
    "-Wl,-z,now",
    "-Wl,-z,noexecstack",
    "-Wl,-z,max-page-size=16384",
    "-llog",
    "-landroid",
    "-ldl",
    "-o", $outUnstripped
)

Write-Host "[INFO] NDK      : $ndk"
Write-Host "[INFO] Compiler : $clang"
Write-Host "[INFO] Mode     : $(if ($Release) { 'Release (stripped)' } else { 'Debug/Test' })"
Write-Host "[INFO] Target   : $TargetLib (arm64-v8a, API $ApiLevel, 16KB aligned)"

& $clang @argsList
if ($LASTEXITCODE -ne 0) {
    throw "Compilation failed with exit code $LASTEXITCODE"
}

Copy-Item -Force -Path $outUnstripped -Destination $outFinal
if ($Release -and (Test-Path $stripTool)) {
    & $stripTool --strip-unneeded $outFinal
    if ($LASTEXITCODE -ne 0) {
        throw "llvm-strip failed with exit code $LASTEXITCODE"
    }
}

$szFinal = (Get-Item $outFinal).Length
Write-Host "[OK] Built      : $outFinal ($szFinal bytes)" -ForegroundColor Green
Write-Host "[OK] Unstripped : $outUnstripped (keep internally for crash symbolication)"

if (Test-Path $readelf) {
    Write-Host "`n=== DT_NEEDED ==="
    & $readelf -d $outFinal | Select-String "NEEDED"
    Write-Host "`n=== Exported JNI symbols ==="
    & $readelf --dyn-syms $outFinal | Select-String "Java_|JNI_OnLoad"
}

if ($InstallToApk) {
    $apkLib = Join-Path $ApkDir "lib\arm64-v8a\libpm_asset.so"
    Copy-Item -Force -Path $outFinal -Destination $apkLib
    Write-Host "`n[OK] Copied to APK workspace: $apkLib" -ForegroundColor Green
}
