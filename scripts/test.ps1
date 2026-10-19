<#
.SYNOPSIS
    Ejecuta la bateria completa de comprobaciones: lint y tests del backend,
    typecheck y build del frontend.

.EXAMPLE
    .\scripts\test.ps1
#>

[CmdletBinding()]
param(
    [switch] $BackendOnly
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$venvPython = Join-Path $backend '.venv\Scripts\python.exe'

if (-not (Test-Path $venvPython)) {
    throw "No existe backend\.venv. Ejecuta primero: .\scripts\setup.ps1"
}

Write-Host '== ruff ==' -ForegroundColor Cyan
Push-Location $backend
try {
    & $venvPython -m ruff check .
    if ($LASTEXITCODE -ne 0) { throw 'ruff ha encontrado errores.' }

    Write-Host '== pytest ==' -ForegroundColor Cyan
    & $venvPython -m pytest
    if ($LASTEXITCODE -ne 0) { throw 'Los tests del backend han fallado.' }
}
finally {
    Pop-Location
}

if (-not $BackendOnly) {
    Write-Host '== frontend build ==' -ForegroundColor Cyan
    Push-Location $frontend
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw 'El build del frontend ha fallado.' }

        Write-Host '== oxlint ==' -ForegroundColor Cyan
        npx oxlint src
        if ($LASTEXITCODE -ne 0) { throw 'oxlint ha encontrado errores.' }
    }
    finally {
        Pop-Location
    }
}

Write-Host ''
Write-Host 'Todas las comprobaciones han pasado.' -ForegroundColor Green
