<#
.SYNOPSIS
    Run PokeMew Patch & Asset Encryption Admin server on http://127.0.0.1:8000
    (serves both REST API, /cdn/*, and built React SPA if frontend/dist exists).
#>
[CmdletBinding()]
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$Lan,
    [switch]$Reload
)

$ErrorActionPreference = "Stop"
if ($Lan) {
    $BindHost = "0.0.0.0"
}
$ProjectDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$BackendDir = Join-Path $ProjectDir "backend"
$VenvPy     = Join-Path $ProjectDir ".venv\Scripts\python.exe"
$py         = if (Test-Path $VenvPy) { $VenvPy } else { "python" }

Write-Host "[INFO] Starting PokeMew Patch Admin + Game Server on http://${BindHost}:${Port}" -ForegroundColor Cyan
Write-Host "[INFO] Web Admin   : http://127.0.0.1:${Port}/"
Write-Host "[INFO] Game Client : http://127.0.0.1:${Port}/play"
Write-Host "[INFO] API Docs    : http://127.0.0.1:${Port}/docs"
if ($BindHost -eq "127.0.0.1") {
    Write-Host "[TIP ] For LDPlayer / Wi-Fi phones, run: .\scripts\run_server.ps1 -Lan" -ForegroundColor Yellow
}
Write-Host "[INFO] First-boot password (if ADMIN_PASSWORD unset): $(Join-Path $ProjectDir 'data\initial_admin_password.txt')"

Push-Location $BackendDir
try {
    $uArgs = @("-m", "uvicorn", "app.main:app", "--host", $BindHost, "--port", "$Port")
    if ($Reload) { $uArgs += "--reload" }
    & $py @uArgs
} finally {
    Pop-Location
}
