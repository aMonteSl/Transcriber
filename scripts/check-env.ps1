<#
.SYNOPSIS
    Comprueba el entorno (Python, Node, FFmpeg, paquetes, GPU) sin instalar nada.

.DESCRIPTION
    Es un atajo de  .\scripts\start.ps1 -Mode check -NoInstall : informa de lo
    que falta o esta bloqueado, pero no toca nada. Para que ademas lo instale,
    usa  .\scripts\start.ps1 -Mode setup .

.EXAMPLE
    .\scripts\check-env.ps1
#>

[CmdletBinding()]
param()

& (Join-Path $PSScriptRoot 'start.ps1') -Mode check -NoInstall
if ($LASTEXITCODE) { exit 1 }
