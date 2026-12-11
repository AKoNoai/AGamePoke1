<#
.SYNOPSIS
    Encrypt hot-update assets (DataAndroid/ + jpg/), regenerate patch_seed.tsv,
    and optionally encrypt plaintext APK assets (game_tip.txt, localize.CHS, patch_seed.tsv).

.DESCRIPTION
    Never overwrites your original asset folder. Outputs encrypted CDN files to -OutAssetRoot
    and encrypted APK asset copies to _asset_crypto\dist\apk_assets\ (unless -ApplyToApkAssets
    is explicitly passed, in which case originals are backed up first).

.EXAMPLE
    .\scripts\encrypt_all.ps1 `
        -AssetRoot "D:\PokeMew_CDN_Original" `
        -OutAssetRoot "D:\PokeMew_CDN_Encrypted" `
        -EncryptApkAssets
#>
[CmdletBinding()]
param(
    [string]$KeyFile = "",
    [string]$AssetRoot = "",
    [string]$OutAssetRoot = "",
    [ValidateSet("full", "head")]
    [string]$Mode = "full",
    [ValidateSet("deterministic", "random")]
    [string]$Nonce = "deterministic",
    [ValidateSet("encrypted", "plaintext")]
    [string]$ManifestMode = "encrypted",
    [switch]$EncryptApkAssets,
    [switch]$EncryptPatchSeed,
    [switch]$ApplyToApkAssets,
    [int]$Workers = 4
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir   = Split-Path -Parent $ScriptDir
$ApkDir    = Split-Path -Parent $RootDir
$ToolPy    = Join-Path $RootDir "tools\pmac_tool.py"

if (-not $KeyFile) {
    $KeyFile = Join-Path $RootDir "pmac_key.json"
}
if (-not (Test-Path $KeyFile)) {
    throw "Key file not found: $KeyFile`nGenerate one first: python `"$ToolPy`" gen-key"
}

$distApkAssets = Join-Path $RootDir "dist\apk_assets"
New-Item -ItemType Directory -Force -Path $distApkAssets | Out-Null

$origManifest = Join-Path $ApkDir "assets\patch_seed.tsv"
$outManifest  = Join-Path $distApkAssets "patch_seed.tsv"

# 1. Hot-update CDN assets (DataAndroid/ + jpg/)
if ($AssetRoot) {
    if (-not (Test-Path $AssetRoot)) {
        throw "AssetRoot not found: $AssetRoot"
    }
    if (-not $OutAssetRoot) {
        throw "Please provide -OutAssetRoot (kept separate from your original -AssetRoot)."
    }
    if ((Resolve-Path $AssetRoot).Path -eq [System.IO.Path]::GetFullPath($OutAssetRoot)) {
        throw "-OutAssetRoot must be a different directory from -AssetRoot to preserve originals."
    }

    Write-Host "`n[1/3] Encrypting hot-update assets -> $OutAssetRoot ..." -ForegroundColor Cyan
    & python $ToolPy encrypt `
        -k $KeyFile `
        -i $AssetRoot `
        -o $OutAssetRoot `
        --mode $Mode `
        --nonce $Nonce `
        -j $Workers
    if ($LASTEXITCODE -ne 0) { throw "Asset encryption failed." }

    if (Test-Path $origManifest) {
        Write-Host "`n[2/3] Updating patch_seed.tsv (mode=$ManifestMode) ..." -ForegroundColor Cyan
        & python $ToolPy update-manifest `
            -m $origManifest `
            -r $OutAssetRoot `
            -o $outManifest `
            --mode $ManifestMode `
            -k $KeyFile
        if ($LASTEXITCODE -ne 0) { throw "Manifest update failed." }

        Write-Host "`n[INFO] Verifying updated manifest ..."
        & python $ToolPy verify-manifest `
            -m $outManifest `
            -r $OutAssetRoot `
            --mode $ManifestMode `
            -k $KeyFile
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "Some manifest entries were missing or mismatched (see above)."
        }
    }
} else {
    Write-Host "[INFO] -AssetRoot not specified; skipping DataAndroid/ + jpg/ encryption."
    if (Test-Path $origManifest) {
        Copy-Item -Force -Path $origManifest -Destination $outManifest
    }
}

# 2. Plaintext files inside APK assets/
if ($EncryptApkAssets) {
    Write-Host "`n[3/3] Encrypting plaintext APK assets into $distApkAssets ..." -ForegroundColor Cyan
    $apkTargets = @("game_tip.txt", "localize.CHS")
    foreach ($name in $apkTargets) {
        $src = Join-Path $ApkDir "assets\$name"
        if (-not (Test-Path $src)) {
            Write-Warning "Skipping missing APK asset: $src"
            continue
        }
        $dst = Join-Path $distApkAssets $name
        & python $ToolPy encrypt -k $KeyFile -i $src -o $dst --mode $Mode --nonce $Nonce -j 1
        if ($LASTEXITCODE -ne 0) { throw "Failed encrypting $name" }
    }

    if ($EncryptPatchSeed -and (Test-Path $outManifest)) {
        $plainCopy = Join-Path $RootDir "dist\patch_seed.plain.tsv"
        Copy-Item -Force -Path $outManifest -Destination $plainCopy
        Write-Host "[INFO] Saved plaintext updated manifest copy: $plainCopy"
        & python $ToolPy encrypt -k $KeyFile -i $plainCopy -o $outManifest --mode $Mode --nonce $Nonce -j 1
        if ($LASTEXITCODE -ne 0) { throw "Failed encrypting patch_seed.tsv" }
    } else {
        Write-Host "[INFO] patch_seed.tsv left plaintext in dist\apk_assets\ (pass -EncryptPatchSeed after hooking TeleBootstrap`$FastNHelper)."
    }

    if ($ApplyToApkAssets) {
        $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
        $backupDir = Join-Path $RootDir "backup_apk_assets_$stamp"
        New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
        foreach ($f in Get-ChildItem -Path $distApkAssets -File) {
            $dst = Join-Path $ApkDir ("assets\" + $f.Name)
            if (Test-Path $dst) {
                Copy-Item -Force -Path $dst -Destination (Join-Path $backupDir $f.Name)
            }
            Copy-Item -Force -Path $f.FullName -Destination $dst
        }
        Write-Host "[OK] Applied encrypted APK assets. Originals backed up to: $backupDir" -ForegroundColor Green
    } else {
        Write-Host "[OK] Staged APK assets in: $distApkAssets (re-run with -ApplyToApkAssets after libpm_asset.so & smali are integrated)." -ForegroundColor Green
    }
}
