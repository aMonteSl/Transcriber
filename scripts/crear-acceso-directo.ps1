<#
.SYNOPSIS
    Crea (o rehace) el acceso directo de Class Transcriber en el Escritorio.

.DESCRIPTION
    El acceso directo abre una ventana de PowerShell que ejecuta
    scripts\start.ps1: comprueba el entorno, instala lo que falte y arranca
    backend y frontend. La ventana se queda abierta con los mensajes; al
    cerrarla (o con Ctrl+C) se paran los servidores.

.EXAMPLE
    .\scripts\crear-acceso-directo.ps1
    .\scripts\crear-acceso-directo.ps1 -Name 'Transcriptor de clases'
#>

[CmdletBinding()]
param(
    [string] $Name = 'Class Transcriber',
    # Carpeta donde dejarlo (por defecto, el Escritorio del usuario).
    [string] $Destination = [Environment]::GetFolderPath('Desktop')
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$launcher = Join-Path $PSScriptRoot 'start.ps1'
$icon = Join-Path $root 'assets\transcriber.ico'
$venvPython = Join-Path $root 'backend\.venv\Scripts\python.exe'

if (-not (Test-Path $launcher)) {
    throw "No se encuentra $launcher"
}

# --- Icono -------------------------------------------------------------------
if (-not (Test-Path $icon)) {
    $python = if (Test-Path $venvPython) { $venvPython } else { 'python' }
    try {
        & $python (Join-Path $PSScriptRoot 'make_icon.py') $icon | Out-Null
    }
    catch {
        Write-Host "No se pudo generar el icono ($($_.Exception.Message)); se usa el de PowerShell." -ForegroundColor Yellow
    }
}

# --- Acceso directo ----------------------------------------------------------
$target = Join-Path $Destination "$Name.lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($target)
$shortcut.TargetPath = (Get-Command powershell.exe).Source
# -NoExit: si algo falla, el mensaje se queda en pantalla en vez de cerrarse.
$shortcut.Arguments = "-NoExit -NoProfile -ExecutionPolicy Bypass -File `"$launcher`""
$shortcut.WorkingDirectory = $root
$shortcut.Description = 'Comprueba el entorno y arranca Class Transcriber (backend + frontend).'
if (Test-Path $icon) {
    $shortcut.IconLocation = "$icon,0"
}
$shortcut.Save()

Write-Host "Acceso directo creado en:" -ForegroundColor Green
Write-Host "  $target"
