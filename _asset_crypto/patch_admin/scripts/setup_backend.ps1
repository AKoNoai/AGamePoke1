<#
.SYNOPSIS
    Create local Python virtual environment (.venv) and install FastAPI backend dependencies.
#>
[CmdletBinding()]
param(
    [switch]$WithDev,
    [switch]$SkipPostgresDriver
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$VenvDir    = Join-Path $ProjectDir ".venv"
$ReqFile    = Join-Path $ProjectDir "backend\requirements.txt"
$DevReqFile = Join-Path $ProjectDir "backend\requirements-dev.txt"

if (-not (Test-Path (Join-Path $VenvDir "Scripts\python.exe"))) {
    Write-Host "[1/2] Creating virtual environment at $VenvDir ..." -ForegroundColor Cyan
    & python -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "Failed creating venv" }
}

$pip = Join-Path $VenvDir "Scripts\pip.exe"
Write-Host "[2/2] Installing backend requirements ..." -ForegroundColor Cyan
if ($SkipPostgresDriver) {
    & $pip install fastapi "uvicorn[standard]" sqlalchemy pydantic python-multipart cryptography
} else {
    & $pip install -r $ReqFile
}
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

if ($WithDev) {
    & $pip install -r $DevReqFile
    if ($LASTEXITCODE -ne 0) { throw "pip install dev requirements failed" }
}

Write-Host "[OK] Backend environment ready: $VenvDir" -ForegroundColor Green
