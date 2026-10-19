<#
.SYNOPSIS
    Prepara el entorno de desarrollo de Class Transcriber (backend + frontend).

.DESCRIPTION
    Crea el entorno virtual de Python, instala las dependencias del backend y
    del frontend y genera los archivos .env a partir de los .env.example.
    Es idempotente: se puede ejecutar varias veces sin efectos secundarios.

.EXAMPLE
    .\scripts\setup.ps1
#>

[CmdletBinding()]
param(
    [switch] $SkipFrontend
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$venvPython = Join-Path $backend '.venv\Scripts\python.exe'

Write-Host '== Backend ==' -ForegroundColor Cyan

if (-not (Test-Path $venvPython)) {
    Write-Host 'Creando entorno virtual en backend\.venv...'
    $python = if (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
    & $python -m venv (Join-Path $backend '.venv')
}

Write-Host 'Instalando dependencias de Python...'
& $venvPython -m pip install --upgrade pip --quiet
& $venvPython -m pip install -r (Join-Path $backend 'requirements-dev.txt') --quiet

$backendEnv = Join-Path $backend '.env'
if (-not (Test-Path $backendEnv)) {
    Copy-Item (Join-Path $backend '.env.example') $backendEnv
    Write-Host 'Creado backend\.env a partir de .env.example'
}

if (-not $SkipFrontend) {
    Write-Host '== Frontend ==' -ForegroundColor Cyan

    Push-Location $frontend
    try {
        npm install
    }
    finally {
        Pop-Location
    }

    $frontendEnv = Join-Path $frontend '.env'
    if (-not (Test-Path $frontendEnv)) {
        Copy-Item (Join-Path $frontend '.env.example') $frontendEnv
        Write-Host 'Creado frontend\.env a partir de .env.example'
    }
}

Write-Host '== Comprobaciones ==' -ForegroundColor Cyan
& (Join-Path $PSScriptRoot 'check-env.ps1')

Write-Host ''
Write-Host 'Listo. Arranca el proyecto con:' -ForegroundColor Green
Write-Host '  .\scripts\dev-backend.ps1'
Write-Host '  .\scripts\dev-frontend.ps1'
