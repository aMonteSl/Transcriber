<#
.SYNOPSIS
    Arranca el servidor de desarrollo de Vite.

.EXAMPLE
    .\scripts\dev-frontend.ps1
#>

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$frontend = Join-Path $root 'frontend'

if (-not (Test-Path (Join-Path $frontend 'node_modules'))) {
    Write-Host 'Instalando dependencias del frontend...' -ForegroundColor Cyan
    Push-Location $frontend
    try { npm install } finally { Pop-Location }
}

Push-Location $frontend
try {
    npm run dev
}
finally {
    Pop-Location
}
