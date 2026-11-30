<#
.SYNOPSIS
    Arranca Class Transcriber comprobando (y arreglando) el entorno antes.

.DESCRIPTION
    Es el punto de entrada para el dia a dia y el destino del acceso directo
    del escritorio. Antes de levantar nada:

      1. Comprueba Python, Node y FFmpeg, y los instala con winget si faltan.
      2. Crea backend\.venv si no existe e instala las dependencias cuando
         cambian los requirements (o cuando alguna falta de verdad).
      3. Instala las dependencias del frontend si cambio package-lock.json.
      4. Crea los .env a partir de los .env.example.
      5. Diagnostica lo que NO se puede arreglar instalando: GPU no visible,
         runtime CUDA incompleto y archivos bloqueados por el Control de
         aplicaciones de Windows (ahi el paquete esta, pero Windows no deja
         cargarlo).

    Despues arranca backend y frontend y abre el navegador. Ctrl+C en esta
    ventana los para.

    El arranque no espera por nada que no necesite: tras las comprobaciones
    instantaneas (existe el entorno, las dependencias no han cambiado) se
    lanzan backend y frontend a la vez, y el diagnostico del punto 5 corre en
    paralelo; su informe aparece cuando termina. Si
    el diagnostico dice que falta un paquete, se reinstala y se reintenta.
    Si la aplicacion ya esta abierta en otra ventana, no se lanza una segunda
    copia: se abre el navegador y listo.

.EXAMPLE
    .\scripts\start.ps1
    .\scripts\start.ps1 -Mode check
    .\scripts\start.ps1 -Port 8080 -NoBrowser
    .\scripts\start.ps1 -ForceInstall
    .\scripts\start.ps1 -Reload
#>

[CmdletBinding()]
param(
    [ValidateSet('all', 'setup', 'check', 'backend', 'frontend')]
    [string] $Mode = 'all',
    [int] $Port = 8000,
    [int] $FrontendPort = 5173,
    # Reinstala las dependencias aunque no hayan cambiado.
    [switch] $ForceInstall,
    # No instala nada: solo informa de lo que falta.
    [switch] $NoInstall,
    # Instala tambien la diarizacion de hablantes (PyTorch, ~3 GB).
    [switch] $Diarization,
    [switch] $NoBrowser,
    # Reinicia el backend al cambiar su codigo. Solo para desarrollar: un
    # reinicio mata la transcripcion que este en curso.
    [switch] $Reload,
    # Segundos tras los que un diagnostico que no termina se da por perdido.
    # No retrasa el arranque: el diagnostico corre en paralelo.
    [ValidateRange(5, 900)]
    [int] $CheckTimeout = 300
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$venvPython = Join-Path $backend '.venv\Scripts\python.exe'
$problems = New-Object System.Collections.Generic.List[string]

# -- Salida ------------------------------------------------------------------

function Write-Step { param([string] $Text) Write-Host "==> $Text" -ForegroundColor Cyan }
function Write-Ok { param([string] $Text) Write-Host "  [OK] $Text" -ForegroundColor Green }
function Write-Warn {
    param([string] $Text)
    Write-Host "  [!]  $Text" -ForegroundColor Yellow
}
function Write-Problem {
    param([string] $Text)
    Write-Host "  [X]  $Text" -ForegroundColor Red
    $problems.Add($Text) | Out-Null
}

# -- Utilidades ---------------------------------------------------------------

function Test-Tool { param([string] $Name) return $null -ne (Get-Command $Name -ErrorAction SilentlyContinue) }

function Install-WithWinget {
    <# Instala un paquete con winget. Devuelve $true si parece haber ido bien. #>
    param([string] $Id, [string] $Label)

    if ($NoInstall) {
        Write-Problem "$Label no esta instalado (ejecuta sin -NoInstall para instalarlo)."
        return $false
    }
    if (-not (Test-Tool 'winget')) {
        Write-Problem "$Label no esta instalado y no hay winget para instalarlo."
        return $false
    }
    Write-Host "     instalando $Label con winget (puede tardar)..." -ForegroundColor DarkGray
    & winget install --id $Id --exact --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        Write-Problem "No se pudo instalar $Label (winget devolvio $LASTEXITCODE)."
        return $false
    }
    return $true
}

function Add-ToolToPath {
    <#
    Anade al PATH de ESTA sesion la carpeta de un ejecutable instalado con
    winget. Los procesos de una sesion abierta antes de la instalacion heredan
    el PATH antiguo: sin esto, FFmpeg "no aparece" aunque este instalado.
    #>
    param([string] $Executable, [string] $PackageGlob)

    if (Test-Tool $Executable) { return $true }
    $packages = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages'
    if (-not (Test-Path $packages)) { return $false }
    $found = Get-ChildItem -Path $packages -Filter "$Executable.exe" -Recurse -ErrorAction SilentlyContinue |
        Where-Object { $_.DirectoryName -like $PackageGlob } |
        Select-Object -First 1
    if ($null -eq $found) { return $false }
    $env:PATH = "$($found.DirectoryName);$env:PATH"
    return (Test-Tool $Executable)
}

function Get-FilesHash {
    <# Hash conjunto de varios archivos, para saber si hay que reinstalar. #>
    param([string[]] $Paths)

    $existing = $Paths | Where-Object { Test-Path $_ }
    if (-not $existing) { return '' }
    $content = ($existing | ForEach-Object { Get-Content -Raw -Path $_ }) -join "`n"
    $stream = [System.IO.MemoryStream]::new([System.Text.Encoding]::UTF8.GetBytes($content))
    return (Get-FileHash -InputStream $stream -Algorithm SHA256).Hash
}

function Copy-EnvExample {
    param([string] $Target)

    if (Test-Path $Target) { return }
    $example = "$Target.example"
    if (Test-Path $example) {
        Copy-Item $example $Target
        Write-Ok "creado $(Split-Path -Leaf (Split-Path -Parent $Target))\$(Split-Path -Leaf $Target)"
    }
}

function Get-PortOwner {
    <#
    PID vivo que escucha en el puerto, si lo hay.

    Windows puede seguir listando un socket de un proceso que ya murio: se
    ignora, porque el puerto se puede usar igualmente y un aviso ahi solo
    confunde.
    #>
    param([int] $Number)

    try {
        $connections = @(Get-NetTCPConnection -LocalPort $Number -State Listen -ErrorAction Stop)
    }
    catch {
        return $null
    }
    foreach ($connection in $connections) {
        if (Get-Process -Id $connection.OwningProcess -ErrorAction SilentlyContinue) {
            return $connection.OwningProcess
        }
    }
    return $null
}

function Get-ProcessLabel {
    param($ProcessId)

    $process = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if ($process) { return "$($process.ProcessName) (PID $ProcessId)" }
    return "PID $ProcessId"
}

function Test-PortFree {
    <#
    True si se puede escuchar en el puerto.

    Se intenta abrir el socket de verdad en vez de mirar la lista de
    conexiones: es la unica comprobacion que no miente (un socket en TIME_WAIT
    aparece ocupado y se puede usar; uno de otro usuario no aparece y no).
    #>
    param([int] $Number)

    $listener = $null
    try {
        $listener = New-Object System.Net.Sockets.TcpListener ([System.Net.IPAddress]::Loopback), $Number
        $listener.Start()
        return $true
    }
    catch {
        return $false
    }
    finally {
        if ($listener) { $listener.Stop() }
    }
}

function Find-FreePort {
    <# Primer puerto libre desde el preferido. 0 si no hay ninguno. #>
    param([int] $Preferred, [int] $Attempts = 20)

    for ($candidate = $Preferred; $candidate -lt $Preferred + $Attempts; $candidate++) {
        if ($candidate -gt 65535) { break }
        if (Test-PortFree -Number $candidate) { return $candidate }
    }
    return 0
}

function Resolve-Port {
    <#
    Puerto donde arrancar: el pedido si esta libre, el siguiente libre si no.

    Que el puerto este ocupado no es motivo para no arrancar: casi siempre es
    una ventana anterior de la propia aplicacion o un servidor de otro
    proyecto, y lo que quiere quien ejecuta esto es abrir la aplicacion.
    #>
    param([int] $Preferred, [string] $Label)

    if (Test-PortFree -Number $Preferred) { return $Preferred }

    $owner = Get-PortOwner -Number $Preferred
    $who = if ($owner) { Get-ProcessLabel $owner } else { 'otro programa' }
    $free = Find-FreePort -Preferred ($Preferred + 1)
    if ($free -eq 0) {
        Write-Problem "El puerto $Preferred lo usa $who y no hay ninguno libre despues."
        return 0
    }
    Write-Warn "El puerto $Preferred lo usa ${who}: el $Label arranca en el $free."
    return $free
}

function Initialize-ChildJob {
    <#
    Mete los servidores en un "job object" de Windows con KILL_ON_JOB_CLOSE:
    cuando muere esta ventana (Ctrl+C, cerrar la X o matar el proceso), Windows
    se lleva por delante a uvicorn y a vite. Sin esto quedan sueltos ocupando
    los puertos, y el siguiente arranque falla sin que se vea por que.
    #>
    if ('TranscriberChildJob' -as [type]) { return $true }

    $source = @'
using System;
using System.Runtime.InteropServices;

public static class TranscriberChildJob
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr CreateJobObject(IntPtr attributes, string name);

    [DllImport("kernel32.dll")]
    private static extern bool SetInformationJobObject(IntPtr job, int infoClass, IntPtr info, uint length);

    [DllImport("kernel32.dll")]
    private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

    [DllImport("kernel32.dll")]
    private static extern IntPtr OpenProcess(uint access, bool inherit, int processId);

    [DllImport("kernel32.dll")]
    private static extern bool CloseHandle(IntPtr handle);

    [StructLayout(LayoutKind.Sequential)]
    private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
    {
        public long PerProcessUserTimeLimit;
        public long PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize;
        public UIntPtr MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass;
        public uint SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IO_COUNTERS
    {
        public ulong ReadOperationCount;
        public ulong WriteOperationCount;
        public ulong OtherOperationCount;
        public ulong ReadTransferCount;
        public ulong WriteTransferCount;
        public ulong OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    {
        public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
        public IO_COUNTERS IoInfo;
        public UIntPtr ProcessMemoryLimit;
        public UIntPtr JobMemoryLimit;
        public UIntPtr PeakProcessMemoryUsed;
        public UIntPtr PeakJobMemoryUsed;
    }

    private const int ExtendedLimitInformation = 9;
    private const uint KillOnJobClose = 0x2000;
    private const uint ProcessAllAccess = 0x001F0FFF;

    private static IntPtr job = IntPtr.Zero;

    public static bool Create()
    {
        if (job != IntPtr.Zero) { return true; }
        job = CreateJobObject(IntPtr.Zero, null);
        if (job == IntPtr.Zero) { return false; }

        var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
        info.BasicLimitInformation.LimitFlags = KillOnJobClose;
        int length = Marshal.SizeOf(info);
        IntPtr buffer = Marshal.AllocHGlobal(length);
        try
        {
            Marshal.StructureToPtr(info, buffer, false);
            return SetInformationJobObject(job, ExtendedLimitInformation, buffer, (uint)length);
        }
        finally
        {
            Marshal.FreeHGlobal(buffer);
        }
    }

    public static bool Add(int processId)
    {
        if (job == IntPtr.Zero) { return false; }
        IntPtr process = OpenProcess(ProcessAllAccess, false, processId);
        if (process == IntPtr.Zero) { return false; }
        try
        {
            return AssignProcessToJobObject(job, process);
        }
        finally
        {
            CloseHandle(process);
        }
    }
}
'@

    try {
        Add-Type -TypeDefinition $source -Language CSharp -ErrorAction Stop
        return [TranscriberChildJob]::Create()
    }
    catch {
        Write-Warn "No se pudo preparar el cierre automatico de los servidores: $($_.Exception.Message)"
        return $false
    }
}

function Add-ToChildJob {
    param([System.Diagnostics.Process] $Process)

    if (-not ('TranscriberChildJob' -as [type])) { return }
    try { [TranscriberChildJob]::Add($Process.Id) | Out-Null } catch { }
}

# -- 1. Herramientas del sistema ----------------------------------------------

function Initialize-Tools {
    Write-Step 'Herramientas del sistema'

    if (Test-Tool 'python') {
        Write-Ok "Python $((& python --version) -replace 'Python ', '')"
    }
    elseif (Install-WithWinget -Id 'Python.Python.3.13' -Label 'Python 3.13') {
        if (Test-Tool 'python') { Write-Ok 'Python instalado' }
        else { Write-Problem 'Python instalado, pero hace falta abrir una ventana nueva para que aparezca en el PATH.' }
    }

    if (Test-Tool 'node') {
        Write-Ok "Node.js $(& node --version)"
    }
    elseif (Install-WithWinget -Id 'OpenJS.NodeJS.LTS' -Label 'Node.js') {
        if (Test-Tool 'node') { Write-Ok 'Node.js instalado' }
        else { Write-Problem 'Node.js instalado, pero hace falta abrir una ventana nueva para que aparezca en el PATH.' }
    }

    # FFmpeg puede estar instalado y no estar en el PATH heredado por esta
    # ventana: antes de instalarlo otra vez, se busca donde lo deja winget.
    if (-not (Test-Tool 'ffmpeg')) {
        if (Add-ToolToPath -Executable 'ffmpeg' -PackageGlob '*Gyan.FFmpeg*') {
            Write-Ok 'FFmpeg encontrado (anadido al PATH de esta ventana)'
        }
        elseif (Install-WithWinget -Id 'Gyan.FFmpeg' -Label 'FFmpeg') {
            if (Add-ToolToPath -Executable 'ffmpeg' -PackageGlob '*Gyan.FFmpeg*') {
                Write-Ok 'FFmpeg instalado'
            }
            else {
                Write-Problem 'FFmpeg instalado, pero hace falta abrir una ventana nueva para usarlo.'
            }
        }
    }
    else {
        Write-Ok ((& ffmpeg -version) | Select-Object -First 1)
    }
}

# -- 2. Backend ----------------------------------------------------------------

function Initialize-Backend {
    Write-Step 'Backend'

    if (-not (Test-Path $venvPython)) {
        if ($NoInstall) {
            Write-Problem 'No existe backend\.venv (ejecuta sin -NoInstall para crearlo).'
            return
        }
        if (-not (Test-Tool 'python')) {
            Write-Problem 'No se puede crear backend\.venv sin Python.'
            return
        }
        Write-Host '     creando entorno virtual en backend\.venv...' -ForegroundColor DarkGray
        & python -m venv (Join-Path $backend '.venv')
        if (-not (Test-Path $venvPython)) {
            Write-Problem 'No se pudo crear el entorno virtual.'
            return
        }
        Write-Ok 'entorno virtual creado'
    }
    else {
        Write-Ok 'entorno virtual'
    }

    $requirements = @(
        (Join-Path $backend 'requirements.txt'),
        (Join-Path $backend 'requirements-dev.txt')
    )
    if ($Diarization) { $requirements += (Join-Path $backend 'requirements-diarization.txt') }

    $stamp = Join-Path $backend '.venv\.requirements.sha256'
    $current = Get-FilesHash -Paths $requirements
    $previous = ''
    if (Test-Path $stamp) { $previous = (Get-Content -Raw -Path $stamp).Trim() }

    if ($ForceInstall -or $current -ne $previous) {
        Install-PythonRequirements -Requirements $requirements -Stamp $stamp -Hash $current
    }
    else {
        Write-Ok 'dependencias de Python al dia'
    }

    Copy-EnvExample -Target (Join-Path $backend '.env')
}

function Install-PythonRequirements {
    param([string[]] $Requirements, [string] $Stamp, [string] $Hash)

    if ($NoInstall) {
        Write-Problem 'Faltan dependencias de Python (ejecuta sin -NoInstall para instalarlas).'
        return
    }
    Write-Host '     instalando dependencias de Python (puede tardar)...' -ForegroundColor DarkGray
    & $venvPython -m pip install --upgrade pip --quiet
    foreach ($file in $Requirements) {
        if (-not (Test-Path $file)) { continue }
        & $venvPython -m pip install -r $file --quiet
        if ($LASTEXITCODE -ne 0) {
            Write-Problem "Fallo la instalacion de $(Split-Path -Leaf $file)."
            return
        }
    }
    Set-Content -Path $Stamp -Value $Hash -Encoding ascii
    Write-Ok 'dependencias de Python instaladas'
}

# -- 3. Frontend ---------------------------------------------------------------

function Initialize-Frontend {
    Write-Step 'Frontend'

    if (-not (Test-Tool 'npm')) {
        Write-Problem 'npm no esta disponible: no se pueden instalar las dependencias del frontend.'
        return
    }

    $stamp = Join-Path $frontend 'node_modules\.install.sha256'
    $current = Get-FilesHash -Paths @(
        (Join-Path $frontend 'package.json'),
        (Join-Path $frontend 'package-lock.json')
    )
    $previous = ''
    if (Test-Path $stamp) { $previous = (Get-Content -Raw -Path $stamp).Trim() }

    if ($ForceInstall -or -not (Test-Path (Join-Path $frontend 'node_modules')) -or $current -ne $previous) {
        if ($NoInstall) {
            Write-Problem 'Faltan dependencias del frontend (ejecuta sin -NoInstall para instalarlas).'
        }
        else {
            Write-Host '     instalando dependencias de Node...' -ForegroundColor DarkGray
            Push-Location $frontend
            try { & npm install } finally { Pop-Location }
            if ($LASTEXITCODE -eq 0) {
                Set-Content -Path $stamp -Value $current -Encoding ascii
                Write-Ok 'dependencias de Node instaladas'
            }
            else {
                Write-Problem "Fallo 'npm install'."
            }
        }
    }
    else {
        Write-Ok 'dependencias de Node al dia'
    }

    Copy-EnvExample -Target (Join-Path $frontend '.env')
}

# -- 4. Diagnostico ------------------------------------------------------------
#
# El diagnostico (scripts\diagnose.py) es informativo y NO forma parte del
# camino de arranque: al lanzar la aplicacion corre en paralelo con los
# servidores y su informe se muestra cuando llega. Nadie espera por el.
# Solo -Mode check y -Mode setup lo ejecutan en primer plano, porque ahi el
# diagnostico es justo lo que se ha pedido.

function Start-Diagnosis {
    <#
    Lanza diagnose.py como proceso aparte y devuelve su seguimiento.
    -Quick: no importa PyTorch ni pyannote (solo mira que esten en disco).
    #>
    param([switch] $Quick)

    if (-not (Test-Path $venvPython)) { return $null }

    $outFile = [System.IO.Path]::GetTempFileName()
    $errFile = [System.IO.Path]::GetTempFileName()
    $arguments = "`"$(Join-Path $PSScriptRoot 'diagnose.py')`" --json"
    if ($Quick) { $arguments += ' --quick' }

    $env:PYTHONUTF8 = '1'
    try {
        # La salida va a archivos: las librerias escriben avisos por la salida
        # de error y PowerShell 5.1 los convertiria en errores del comando.
        $process = Start-Process -FilePath $venvPython -ArgumentList $arguments `
            -NoNewWindow -PassThru `
            -RedirectStandardOutput $outFile -RedirectStandardError $errFile
    }
    catch {
        Remove-Item -Path $outFile, $errFile -Force -ErrorAction SilentlyContinue
        Write-Warn "No se pudo ejecutar el diagnostico del entorno: $($_.Exception.Message)"
        return $null
    }
    Add-ToChildJob -Process $process
    return @{
        Process = $process
        Out     = $outFile
        Err     = $errFile
        Watch   = [System.Diagnostics.Stopwatch]::StartNew()
    }
}

function Stop-Diagnosis {
    <# Mata el diagnostico si sigue vivo y borra sus archivos temporales. #>
    param($Diagnosis)

    if ($null -eq $Diagnosis) { return }
    if (-not $Diagnosis.Process.HasExited) {
        # /T: python.exe del venv es un lanzador; el interprete es su hijo.
        & taskkill /F /T /PID $Diagnosis.Process.Id *> $null
    }
    Remove-Item -Path $Diagnosis.Out, $Diagnosis.Err -Force -ErrorAction SilentlyContinue
}

function Receive-Diagnosis {
    <# Informe de un diagnostico ya terminado ($null si no se pudo leer). #>
    param($Diagnosis)

    try {
        $raw = Get-Content -Path $Diagnosis.Out -Encoding UTF8 -ErrorAction SilentlyContinue |
            Where-Object { $_.TrimStart().StartsWith('{') } |
            Select-Object -Last 1
        if ($raw) {
            try { return ($raw | ConvertFrom-Json) } catch { }
        }
        Write-Warn 'No se pudo leer el diagnostico del entorno.'
        Get-Content -Path $Diagnosis.Err -Encoding UTF8 -ErrorAction SilentlyContinue |
            Select-Object -Last 5 |
            ForEach-Object { Write-Host "       $_" -ForegroundColor DarkGray }
        return $null
    }
    finally {
        Stop-Diagnosis $Diagnosis
    }
}

function Show-Diagnosis {
    <#
    Traduce el informe. -Brief (arranque normal): lo que esta bien se resume
    en una linea y solo se detalla lo que hay que mirar.
    #>
    param($Report, [switch] $Brief)

    $ok = 0
    foreach ($check in @($Report.packages) + @($Report.tools) + @($Report.gpu)) {
        switch ($check.status) {
            'ok' {
                $ok++
                if (-not $Brief) { Write-Ok "$($check.name) $($check.detail)".TrimEnd() }
            }
            'opcional' { Write-Warn "$($check.name): $($check.detail)" }
            'bloqueado' { Write-Problem "$($check.name): bloqueado por el Control de aplicaciones de Windows." }
            default { Write-Problem "$($check.name): $($check.detail)" }
        }
    }
    if ($Brief) { Write-Ok "entorno comprobado ($ok comprobaciones correctas)" }

    if (@($Report.packages) | Where-Object { $_.status -eq 'bloqueado' }) {
        Show-AppControlHelp -Enabled $Report.app_control_enabled
    }
}

function Test-MissingPackages {
    param($Report)

    return $null -ne $Report -and @($Report.missing_packages).Count -gt 0
}

function Repair-PythonRequirements {
    <# Reinstala las dependencias cuando el diagnostico dice que falta alguna. #>
    $requirements = @(
        (Join-Path $backend 'requirements.txt'),
        (Join-Path $backend 'requirements-dev.txt')
    )
    Write-Host '     faltan paquetes: reinstalando dependencias...' -ForegroundColor DarkGray
    Install-PythonRequirements -Requirements $requirements `
        -Stamp (Join-Path $backend '.venv\.requirements.sha256') `
        -Hash (Get-FilesHash -Paths $requirements)
}

function Invoke-Diagnosis {
    <#
    Diagnostico completo en primer plano (-Mode check / setup). Si faltan
    paquetes de verdad, los instala y repite una vez.
    #>
    param([switch] $Repaired)

    Write-Step 'Comprobaciones'
    $mark = $problems.Count
    if (-not (Test-Path $venvPython)) {
        Write-Problem 'Sin entorno virtual no se puede comprobar el motor de transcripcion.'
        return
    }

    Write-Host '     cargando el motor, PyTorch y pyannote (hasta un minuto la primera vez)...' -ForegroundColor DarkGray
    $diagnosis = Start-Diagnosis
    if ($null -eq $diagnosis) { return }
    if (-not $diagnosis.Process.WaitForExit($CheckTimeout * 1000)) {
        Stop-Diagnosis $diagnosis
        Write-Problem "El diagnostico no ha terminado en $CheckTimeout s (ampliable con -CheckTimeout)."
        return
    }
    $report = Receive-Diagnosis $diagnosis
    if ($null -eq $report) { return }
    Show-Diagnosis -Report $report

    if ((Test-MissingPackages $report) -and -not $Repaired -and -not $NoInstall) {
        Repair-PythonRequirements
        # Solo se olvidan los problemas de este diagnostico (se va a repetir),
        # no los de los pasos anteriores.
        $problems.RemoveRange($mark, $problems.Count - $mark)
        Invoke-Diagnosis -Repaired
    }
}

function Show-AppControlHelp {
    param($Enabled)

    Write-Host ''
    Write-Host '  El Control de aplicaciones inteligente de Windows esta bloqueando' -ForegroundColor Yellow
    Write-Host '  archivos del motor de transcripcion (CTranslate2). NO faltan: estan' -ForegroundColor Yellow
    Write-Host '  instalados, pero Windows no deja cargarlos por no estar firmados.' -ForegroundColor Yellow
    Write-Host ''
    Write-Host '  Sin ellos la aplicacion arranca, pero no puede transcribir.' -ForegroundColor Yellow
    Write-Host ''
    Write-Host '  Como desbloquearlo (lo tienes que hacer tu, es un ajuste de seguridad):' -ForegroundColor Yellow
    Write-Host '    1. Abre  Seguridad de Windows > Control de aplicaciones y navegador.'
    Write-Host '    2. Entra en  Control de aplicaciones inteligente  y ponlo en  Desactivado.'
    Write-Host '    3. Vuelve a lanzar este script.'
    Write-Host ''
    Write-Host '  Ojo: Windows solo permite desactivarlo una vez; para volver a activarlo' -ForegroundColor DarkGray
    Write-Host '  hay que reinstalar Windows. Si prefieres no tocarlo, la aplicacion se' -ForegroundColor DarkGray
    Write-Host '  queda sin transcripcion (el resto: biblioteca, audio y exports, funciona).' -ForegroundColor DarkGray
    if ($Enabled -eq $false) {
        Write-Host ''
        Write-Host '  (El registro dice que ya esta desactivado: reinicia el equipo para' -ForegroundColor DarkGray
        Write-Host '  que el cambio surta efecto.)' -ForegroundColor DarkGray
    }
    Write-Host ''
}

# -- 5. Arranque ---------------------------------------------------------------

function Test-PortOpen {
    <#
    True si alguien escucha en ese puerto de este equipo (IPv4 o IPv6).

    Es la pregunta barata que se hace mientras un servidor arranca. Una
    peticion HTTP a un puerto todavia cerrado tarda ~2 s en fallar en Windows
    (reintenta la conexion), y eso convertia cada sondeo en una espera.
    #>
    param([int] $Number)

    foreach ($address in @('127.0.0.1', '::1')) {
        $client = $null
        try {
            $ip = [System.Net.IPAddress]::Parse($address)
            $client = New-Object System.Net.Sockets.TcpClient ($ip.AddressFamily)
            if ($client.ConnectAsync($ip, $Number).Wait(60) -and $client.Connected) { return $true }
        }
        catch { }
        finally {
            if ($null -ne $client) { $client.Close() }
        }
    }
    return $false
}

function Get-HttpBody {
    <#
    Cuerpo de la respuesta de una URL local, o $null si nadie contesta.

    Un 4xx tambien cuenta como "contesta" (devuelve cadena vacia). Se usa
    HttpWebRequest sin proxy en vez de Invoke-WebRequest: en PowerShell 5.1
    este busca primero un proxy del sistema, y esa busqueda puede anadir
    varios segundos a CADA consulta a localhost.
    #>
    param([string] $Url, [int] $TimeoutSeconds = 3)

    $port = ([System.Uri] $Url).Port
    if (-not (Test-PortOpen -Number $port)) { return $null }

    $response = $null
    try {
        $request = [System.Net.HttpWebRequest] [System.Net.WebRequest]::Create($Url)
        $request.Proxy = $null
        $request.KeepAlive = $false
        $request.Timeout = $TimeoutSeconds * 1000
        $request.ReadWriteTimeout = $TimeoutSeconds * 1000
        $response = $request.GetResponse()
        $reader = New-Object System.IO.StreamReader ($response.GetResponseStream())
        try { return $reader.ReadToEnd() } finally { $reader.Dispose() }
    }
    catch {
        # El servidor contesto con un error HTTP: esta vivo.
        for ($e = $_.Exception; $null -ne $e; $e = $e.InnerException) {
            if ($e -is [System.Net.WebException] -and $null -ne $e.Response) {
                $status = [int] $e.Response.StatusCode
                $e.Response.Close()
                if ($status -lt 500) { return '' }
                return $null
            }
        }
        return $null
    }
    finally {
        if ($null -ne $response) { $response.Close() }
    }
}

function Test-Http {
    <# True si la URL contesta algo (aunque sea un 404). #>
    param([string] $Url, [int] $TimeoutSeconds = 3)

    return $null -ne (Get-HttpBody -Url $Url -TimeoutSeconds $TimeoutSeconds)
}

function Test-OurBackend {
    <# True si en ese puerto ya contesta un backend de Class Transcriber. #>
    param([int] $Number)

    $body = Get-HttpBody -Url "http://127.0.0.1:$Number/" -TimeoutSeconds 2
    return [bool] ($body -and $body.Contains('"service"') -and $body.Contains('"api"'))
}

function Test-OurFrontend {
    <# True si en ese puerto ya contesta la interfaz de Class Transcriber. #>
    param([int] $Number)

    $body = Get-HttpBody -Url "http://localhost:$Number/" -TimeoutSeconds 2
    return [bool] ($body -and $body.Contains('Class Transcriber'))
}

function Get-CorsOrigins {
    <#
    Origenes que el backend debe aceptar cuando la interfaz no esta en el
    puerto de siempre: los configurados en backend\.env mas el puerto real.
    Sin esto, el navegador bloquea todas las llamadas a la API y la aplicacion
    parece rota aunque los dos servidores esten bien.
    #>
    param([int] $Number)

    $origins = @('http://localhost:5173', 'http://127.0.0.1:5173')
    $pattern = '^\s*CORS_ORIGINS\s*=\s*(.+?)\s*$'
    $envFile = Join-Path $backend '.env'
    if (Test-Path $envFile) {
        $line = Get-Content -Path $envFile | Where-Object { $_ -match $pattern } | Select-Object -Last 1
        if ($line -and $line -match $pattern) {
            $value = $Matches[1].Trim('"', "'")
            if (-not $value.StartsWith('[')) {
                $origins = @($value.Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ })
            }
        }
    }
    foreach ($origin in @("http://localhost:$Number", "http://127.0.0.1:$Number")) {
        if ($origins -notcontains $origin) { $origins += $origin }
    }
    return ($origins -join ',')
}

function Stop-Servers {
    param([System.Diagnostics.Process[]] $Processes)

    foreach ($process in $Processes) {
        if ($null -ne $process -and -not $process.HasExited) {
            # /T: uvicorn y vite arrancan procesos hijos que heredan el puerto.
            & taskkill /F /T /PID $process.Id *> $null
        }
    }
}

function Start-BackendProcess {
    <# Lanza uvicorn en $Port y devuelve el proceso. #>
    $arguments = @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$Port")
    if ($Reload) {
        # Solo se vigila el codigo de la aplicacion: sin --reload-dir uvicorn
        # vigila toda la carpeta, entorno virtual incluido.
        $arguments += @('--reload', '--reload-dir', 'app')
    }
    # -NoNewWindow: comparte la consola del lanzador, asi que al cerrarla (o
    # con Ctrl+C) se para con ella y no quedan servidores sueltos.
    $server = Start-Process -FilePath $venvPython -ArgumentList $arguments `
        -WorkingDirectory $backend -NoNewWindow -PassThru
    Add-ToChildJob -Process $server
    return $server
}

function Start-FrontendProcess {
    <#
    Lanza Vite en $FrontendPort y devuelve el proceso.

    Se llama a Vite directamente con node: pasar por `npm run dev` arranca
    antes cmd y npm solo para acabar ejecutando esto mismo. Con --strictPort
    Vite no cambia de puerto por su cuenta, que nos dejaria anunciando una
    direccion equivocada; el puerto libre ya lo hemos elegido aqui.
    #>
    $vite = Join-Path $frontend 'node_modules\vite\bin\vite.js'
    if ((Test-Path $vite) -and (Test-Tool 'node')) {
        $server = Start-Process -FilePath (Get-Command node).Source `
            -ArgumentList "`"$vite`"", '--port', "$FrontendPort", '--strictPort' `
            -WorkingDirectory $frontend -NoNewWindow -PassThru
    }
    else {
        $server = Start-Process -FilePath 'cmd.exe' `
            -ArgumentList '/c', "npm run dev -- --port $FrontendPort --strictPort" `
            -WorkingDirectory $frontend -NoNewWindow -PassThru
    }
    Add-ToChildJob -Process $server
    return $server
}

function Start-Servers {
    <#
    Arranca lo que haga falta y devuelve @{ Backend; Frontend; Processes }.
    Processes vacio = no se pudo arrancar (el motivo ya esta en pantalla).
    #>
    param([switch] $BackendOnly, [switch] $FrontendOnly, [switch] $ReuseBackend)

    $started = @{ Backend = $null; Frontend = $null; Processes = @() }
    Initialize-ChildJob | Out-Null

    # Los dos puertos se eligen ANTES de arrancar nada: el backend necesita
    # saber donde va a estar la interfaz (CORS) y la interfaz, donde el backend.
    if (-not $FrontendOnly -and -not $ReuseBackend) {
        $script:Port = Resolve-Port -Preferred $Port -Label 'backend'
        if ($Port -eq 0) { return $started }
    }
    if (-not $BackendOnly) {
        $script:FrontendPort = Resolve-Port -Preferred $FrontendPort -Label 'frontend'
        if ($FrontendPort -eq 0) { return $started }
    }

    if (-not $FrontendOnly) {
        # El frontend tiene su URL de la API en frontend\.env, que apunta al
        # puerto de siempre. Si el backend ha acabado en otro, se le pasa por
        # el entorno: Vite da prioridad a las variables VITE_* del proceso.
        $env:VITE_API_BASE_URL = "http://localhost:$Port"
    }

    Write-Step 'Arrancando'
    if (-not $FrontendOnly -and -not $ReuseBackend) {
        if (-not $BackendOnly -and $FrontendPort -ne 5173) {
            $env:CORS_ORIGINS = Get-CorsOrigins -Number $FrontendPort
        }
        $started.Backend = Start-BackendProcess
        $started.Processes += $started.Backend
    }
    if (-not $BackendOnly) {
        $started.Frontend = Start-FrontendProcess
        $started.Processes += $started.Frontend
    }

    return $started
}

function Wait-ForServers {
    <#
    Vigila los servidores desde que se lanzan hasta que se cierran.

    No hay esperas fijas: backend, frontend y diagnostico arrancan a la vez y
    aqui solo se va mirando quien ha llegado. El navegador se abre en cuanto
    contestan los dos servidores (la interfaz sin API solo muestra errores).
    El diagnostico es aparte: su informe se imprime cuando termina y nunca
    retrasa nada.

    Si el diagnostico dice que faltan paquetes, se reinstalan las dependencias
    y se relanza el backend una vez (aunque hubiera muerto al arrancar).
    Si un servidor se cae despues, se dice cual y se para el otro: medio
    programa en pie solo da errores que no se entienden.
    #>
    param(
        [hashtable] $Servers,
        [string] $Url,
        $Diagnosis = $null
    )

    $withBackend = $null -ne $Servers.Backend
    $withFrontend = $null -ne $Servers.Frontend
    $backendReady = -not $withBackend
    $frontendReady = -not $withFrontend
    $pending = -not $NoBrowser -and $Url
    $repaired = $false
    $stuckWarned = $false
    $watch = [System.Diagnostics.Stopwatch]::StartNew()

    if ($withBackend) { Write-Host "  API        http://localhost:$Port/docs" -ForegroundColor DarkGray }
    Write-Host "  Interfaz   $Url" -ForegroundColor Green
    Write-Host '  Ctrl+C aqui para parar los servidores.' -ForegroundColor DarkGray
    Write-Host ''

    try {
        while ($true) {
            # Mientras algo arranca se mira a menudo; despues, solo se vigila.
            $settled = $backendReady -and $frontendReady -and $null -eq $Diagnosis
            Start-Sleep -Milliseconds $(if ($settled) { 800 } else { 100 })

            # -- Diagnostico en paralelo ---------------------------------
            $report = $null
            if ($null -ne $Diagnosis) {
                if ($Diagnosis.Process.HasExited) {
                    $report = Receive-Diagnosis $Diagnosis
                    $Diagnosis = $null
                    if ($null -ne $report) { Show-Diagnosis -Report $report -Brief }
                }
                elseif ($Diagnosis.Watch.Elapsed.TotalSeconds -gt $CheckTimeout) {
                    Stop-Diagnosis $Diagnosis
                    $Diagnosis = $null
                    Write-Warn "El diagnostico del entorno no ha terminado en $CheckTimeout s y se ha descartado (no afecta a la aplicacion)."
                }
            }

            # -- Reparacion: una sola vez --------------------------------
            $backendDied = $withBackend -and $Servers.Backend.HasExited
            if ((Test-MissingPackages $report) -and -not $repaired -and -not $NoInstall) {
                $repaired = $true
                Stop-Diagnosis $Diagnosis
                $Diagnosis = $null
                Stop-Servers -Processes @($Servers.Backend)
                Repair-PythonRequirements
                $Servers.Backend = Start-BackendProcess
                $Servers.Processes = @($Servers.Backend, $Servers.Frontend | Where-Object { $null -ne $_ })
                $backendReady = $false
                $watch.Restart()
                continue
            }

            # -- Servidores caidos ---------------------------------------
            if ($backendDied) {
                # Muerto al arrancar con el diagnostico aun en marcha: se le
                # deja terminar, porque si lo que pasa es que falta un paquete
                # se arregla solo (arriba) en vez de darlo por perdido.
                if (-not $backendReady -and $null -ne $Diagnosis -and -not $repaired -and -not $NoInstall) { continue }
                if ($backendReady) { Write-Problem 'El backend se ha parado (el motivo esta en los mensajes de arriba).' }
                else { Write-Problem 'El backend no ha podido arrancar: el error esta en los mensajes de arriba.' }
                break
            }
            if ($withFrontend -and $Servers.Frontend.HasExited) {
                Write-Problem 'El frontend se ha parado (el motivo esta en los mensajes de arriba).'
                break
            }

            # -- Quien ha llegado ya -------------------------------------
            if (-not $backendReady -and (Test-Http -Url "http://127.0.0.1:$Port/" -TimeoutSeconds 2)) {
                $backendReady = $true
                Write-Ok ('backend listo ({0:N1} s)' -f $watch.Elapsed.TotalSeconds)
            }
            if (-not $frontendReady -and (Test-Http -Url $Url -TimeoutSeconds 2)) {
                $frontendReady = $true
                Write-Ok ('frontend listo ({0:N1} s)' -f $watch.Elapsed.TotalSeconds)
            }
            if ($pending -and $backendReady -and $frontendReady) {
                Start-Process $Url
                $pending = $false
            }
            if (-not $stuckWarned -and -not $backendReady -and $watch.Elapsed.TotalSeconds -gt 60) {
                $stuckWarned = $true
                Write-Warn 'El backend sigue sin responder (mira los mensajes de arriba). Se sigue esperando.'
            }
        }
    }
    finally {
        Stop-Diagnosis $Diagnosis
        Stop-Servers -Processes $Servers.Processes
        Write-Host 'Servidores detenidos.' -ForegroundColor Cyan
    }
}

# -- Main ----------------------------------------------------------------------

Write-Host ''
Write-Host ' Class Transcriber' -ForegroundColor White
Write-Host " $root" -ForegroundColor DarkGray
Write-Host ''

# Si ya hay una copia en marcha no se lanza otra: dos backends sobre los mismos
# datos se pisan (la limpieza de arranque del segundo se llevaria los
# temporales de la transcripcion que el primero tenga a medias).
$reuseBackend = $false
if ($Mode -eq 'all' -or $Mode -eq 'backend') {
    if (Test-OurBackend -Number $Port) {
        if ($Mode -eq 'backend') {
            Write-Ok "El backend ya esta en marcha en http://localhost:$Port (otra ventana)."
            exit 0
        }
        if (Test-OurFrontend -Number $FrontendPort) {
            $url = "http://localhost:$FrontendPort"
            Write-Ok "Class Transcriber ya esta abierto en otra ventana: $url"
            Write-Host '       Para reiniciarlo, cierra antes esa ventana (o pulsa Ctrl+C en ella).' -ForegroundColor DarkGray
            if (-not $NoBrowser) { Start-Process $url }
            exit 0
        }
        Write-Warn "Ya hay un backend en marcha en el puerto $Port (otra ventana): se usa ese y solo se arranca la interfaz."
        $reuseBackend = $true
    }
}

switch ($Mode) {
    'check' {
        Initialize-Tools
        Invoke-Diagnosis
    }
    'setup' {
        Initialize-Tools
        Initialize-Backend
        Initialize-Frontend
        Invoke-Diagnosis
    }
    'backend' {
        Initialize-Tools
        Initialize-Backend
        $servers = Start-Servers -BackendOnly
        if ($servers.Processes.Count -gt 0) {
            Wait-ForServers -Servers $servers -Url "http://localhost:$Port/docs" -Diagnosis (Start-Diagnosis -Quick)
        }
    }
    'frontend' {
        Initialize-Tools
        Initialize-Frontend
        $servers = Start-Servers -FrontendOnly
        if ($servers.Processes.Count -gt 0) {
            Wait-ForServers -Servers $servers -Url "http://localhost:$FrontendPort"
        }
    }
    default {
        Initialize-Tools
        if (-not $reuseBackend) { Initialize-Backend }
        Initialize-Frontend
        $servers = Start-Servers -ReuseBackend:$reuseBackend
        $expected = if ($reuseBackend) { 1 } else { 2 }
        if ($servers.Processes.Count -lt $expected) {
            Stop-Servers -Processes $servers.Processes
        }
        else {
            $diagnosis = if ($reuseBackend) { $null } else { Start-Diagnosis -Quick }
            Wait-ForServers -Servers $servers -Url "http://localhost:$FrontendPort" -Diagnosis $diagnosis
        }
    }
}

if ($problems.Count -gt 0) {
    Write-Host ''
    Write-Host " Resumen: $($problems.Count) cosa(s) que revisar" -ForegroundColor Yellow
    foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Yellow }
    Write-Host ''
    if ($Mode -eq 'check' -or $Mode -eq 'setup') { exit 1 }
}
