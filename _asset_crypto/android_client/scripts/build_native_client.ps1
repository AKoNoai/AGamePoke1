<#
.SYNOPSIS
    Compile standalone libpm_client_crypto.so for arm64-v8a and x86_64 using Android NDK clang.
#>
[CmdletBinding()]
param(
    [string]$NdkPath = "",
    [int]$ApiLevel = 24
)

$ErrorActionPreference = "Stop"

$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$ClientDir   = Split-Path -Parent $ScriptDir
$CryptoRoot  = Split-Path -Parent $ClientDir
$NativeDir   = Join-Path $CryptoRoot "native"
$KeyHeader   = Join-Path $NativeDir "src\pmac_key_gen.h"

if (-not (Test-Path $KeyHeader)) {
    throw "Missing $KeyHeader"
}

function Find-AndroidNdk {
    param([string]$Hint)
    if ($Hint -and (Test-Path $Hint)) { return (Resolve-Path $Hint).Path }
    foreach ($parent in @("D:\Android\Sdk\ndk", "$env:LOCALAPPDATA\Android\Sdk\ndk", "C:\Android\Sdk\ndk")) {
        if ($parent -and (Test-Path $parent)) {
            $sub = Get-ChildItem -Path $parent -Directory -ErrorAction SilentlyContinue |
                   Sort-Object Name -Descending | Select-Object -First 1
            if ($sub -and (Test-Path (Join-Path $sub.FullName "toolchains\llvm\prebuilt\windows-x86_64\bin\clang.exe"))) {
                return $sub.FullName
            }
        }
    }
    throw "Android NDK not found under D:\Android\Sdk\ndk"
}

$ndk       = Find-AndroidNdk -Hint $NdkPath
$tcBin     = Join-Path $ndk "toolchains\llvm\prebuilt\windows-x86_64\bin"
$clang     = Join-Path $tcBin "clang.exe"
$stripTool = Join-Path $tcBin "llvm-strip.exe"
$readelf   = Join-Path $tcBin "llvm-readelf.exe"

$sources = @(
    (Join-Path $NativeDir "src\chacha20_poly1305.c"),
    (Join-Path $NativeDir "src\pmac_container.c"),
    (Join-Path $ClientDir "native\pmac_client_jni.c")
)

$abis = @(
    @{ Abi = "arm64-v8a"; Target = "aarch64-none-linux-android$ApiLevel" },
    @{ Abi = "x86_64";    Target = "x86_64-none-linux-android$ApiLevel" }
)

foreach ($entry in $abis) {
    $abi    = $entry.Abi
    $target = $entry.Target
    $outDir = Join-Path $ClientDir "build\jniLibs\$abi"
    $symDir = Join-Path $ClientDir "build\symbols\$abi"
    New-Item -ItemType Directory -Force -Path $outDir | Out-Null
    New-Item -ItemType Directory -Force -Path $symDir | Out-Null

    $unstripped = Join-Path $symDir "libpm_client_crypto.so"
    $finalSo    = Join-Path $outDir "libpm_client_crypto.so"

    $argsList = @(
        "--target=$target",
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
        "-DPMAC_SILENT_LOG=1",
        "-I$(Join-Path $NativeDir 'include')",
        "-I$(Join-Path $NativeDir 'src')"
    ) + $sources + @(
        "-Wl,--gc-sections",
        "-Wl,--exclude-libs,ALL",
        "-Wl,-z,relro",
        "-Wl,-z,now",
        "-Wl,-z,noexecstack",
        "-Wl,-z,max-page-size=16384",
        "-llog",
        "-o", $unstripped
    )

    Write-Host "[BUILD] libpm_client_crypto.so ($abi / API $ApiLevel)..." -ForegroundColor Cyan
    & $clang @argsList
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to compile $abi (exit $LASTEXITCODE)"
    }
    Copy-Item -Force -Path $unstripped -Destination $finalSo
    & $stripTool --strip-unneeded $finalSo
    if ($LASTEXITCODE -ne 0) {
        throw "llvm-strip failed for $abi"
    }
    $sz = (Get-Item $finalSo).Length
    Write-Host "[OK] $finalSo ($sz bytes)" -ForegroundColor Green
    & $readelf --dyn-syms $finalSo | Select-String "Java_com_mygame"
}
