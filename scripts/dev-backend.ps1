<#
.SYNOPSIS
    Arranca el backend FastAPI en modo desarrollo (con recarga automatica).

.EXAMPLE
    .\scripts\dev-backend.ps1
    .\scripts\dev-backend.ps1 -Port 8080
#>

[CmdletBinding()]
param(
    [string] $BindHost = '127.0.0.1',
    [int] $Port = 8000
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$venvPython = Join-Path $backend '.venv\Scripts\python.exe'

if (-not (Test-Path $venvPython)) {
    throw "No existe backend\.venv. Ejecuta primero: .\scripts\setup.ps1"
}

Push-Location $backend
try {
    & $venvPython -m uvicorn app.main:app --reload --host $BindHost --port $Port
}
finally {
    Pop-Location
}
