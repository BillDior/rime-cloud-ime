[CmdletBinding()]
param(
    [ValidateSet('Start','Stop','Status','Restart')]
    [string]$Action='Status',
    [string]$Root,
    [ValidateSet('0.48','0.64','0.8','2.0')]
    [string]$Chunk='0.48',
    [ValidateSet('audio','chat')]
    [string]$Mode='chat',
    [switch]$Boot
)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'runtime-root.ps1')
$Root = Get-VoiceRuntimeRoot $Root
$rootPath = (Resolve-Path -LiteralPath $Root).Path
$py = Join-Path $rootPath 'venv\Scripts\python.exe'
$standalone = Join-Path $rootPath 'boot\runtime\python.exe'
if ($Boot) { $py = $standalone }
$engine = Join-Path $rootPath 'bin\llama-server.exe'
$model = Join-Path $rootPath 'models\Qwen3-ASR-1.7B-Q8_0.gguf'
$encoder = Join-Path $rootPath 'models\mmproj-Qwen3-ASR-1.7B-BF16.gguf'
$bridge = Join-Path $PSScriptRoot 'bridge.py'
$warmup = Join-Path $PSScriptRoot '..\..\clients\trime-bibi\samples\sample-0.pcm'
$stateFile = Join-Path $rootPath 'local-service.json'
function Get-LocalAsrHealth([int]$Port) {
    try {
        return Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
    } catch { return $null }
}
function Stop-LocalAsr {
    if (!(Test-Path -LiteralPath $stateFile)) {return}
    $state = Get-Content -Raw -LiteralPath $stateFile | ConvertFrom-Json
    foreach ($record in @($state.bridge,$state.engine)) {
        if (!$record) {continue}
        $p = Get-Process -Id $record.id -ErrorAction SilentlyContinue
        if ($p -and $p.SessionId -eq 0 -and !$p.StartTime) {
            throw 'The model belongs to the boot session. Use the boot task to stop it.'
        }
        if (!$p -or $p.StartTime.ToUniversalTime().Ticks.ToString() -ne $record.ticks) {continue}
        $expected = if ($record.id -eq $state.bridge.id) {
            @((Join-Path $rootPath 'venv\Scripts\python.exe'), $standalone)
        } else { @($engine) }
        if ($p.Path -notin $expected) {throw 'Unexpected process identity. Refusing to stop it.'}
        # The Windows venv launcher runs a child Python interpreter.
        if ($record.id -eq $state.bridge.id) {
            $children=Get-CimInstance Win32_Process -Filter "ParentProcessId=$($record.id)"
            foreach ($child in $children) {
                if ($child.Name -like 'python*.exe' -and $child.CommandLine.Contains($bridge)) {
                    Stop-Process -Id $child.ProcessId -ErrorAction SilentlyContinue
                }
            }
        }
        if (!$p.HasExited) { Stop-Process -InputObject $p -ErrorAction SilentlyContinue }
        $null = $p.WaitForExit(5000)
    }
    Remove-Item -LiteralPath $stateFile
}
function Save-LocalAsrState($State) {
    $State | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 -LiteralPath $stateFile
}
function New-LocalAsrRecord($Process) {
    return @{id=$Process.Id; ticks=$Process.StartTime.ToUniversalTime().Ticks.ToString()}
}
function Wait-LocalAsr($Process,[int]$Port) {
    for ($i=0;$i -lt 160;$i++) {
        if ($Process.HasExited) {throw "Process for $Port exited ($($Process.ExitCode)). Check the runtime and model files."}
        $health=Get-LocalAsrHealth $Port
        if ($health.status -eq 'ok') {return}
        Start-Sleep -Milliseconds 500
    }
    throw "Timeout waiting for port $Port"
}
if ($Action -in 'Stop','Restart') {
    Stop-LocalAsr
    if ($Action -eq 'Stop') {return}
}
if ($Action -eq 'Status') {
    $health=Get-LocalAsrHealth 8781
    if ($null -eq $health) {Write-Output 'Offline'} else {$health | ConvertTo-Json -Compress}
    return
}
if ((Get-LocalAsrHealth 8781).model -eq 'Qwen3-ASR-1.7B') {
    Write-Output 'Already running. Use Restart to change settings.'
    return
}
if (Test-Path -LiteralPath $stateFile) { Stop-LocalAsr }
$ports=[System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port
if (8781 -in $ports -or 18782 -in $ports) {throw 'Port 8781 or 18782 already occupied. No unrelated process will be stopped.'}
foreach($file in @($py,$engine,$model,$encoder,$bridge,$warmup)) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) {throw "Missing $file"}
}
$state=@{}
try {
    $opts = @('-m',"""$model""",'--mmproj',"""$encoder""",'--host','127.0.0.1','--port','18782',
        '-ngl','99','-c','4096','-np','1','--no-ui','--offline','--cache-ram','0','--no-cache-idle-slots',
        '--cors-origins','localhost','--no-cache-prompt','--log-disable')
    $process=Start-Process -WindowStyle Hidden -FilePath $engine -WorkingDirectory (Split-Path $engine) -ArgumentList $opts -PassThru
    $state.engine=New-LocalAsrRecord $process
    Save-LocalAsrState $state
    Wait-LocalAsr $process 18782
    $process=Start-Process -WindowStyle Hidden -FilePath $py -WorkingDirectory $PSScriptRoot -ArgumentList @('-B',"""$bridge""",'--chunk',$Chunk,'--mode',$Mode,'--warmup',"""$warmup""") -PassThru
    $state.bridge=New-LocalAsrRecord $process
    Save-LocalAsrState $state
    Wait-LocalAsr $process 8781
    Get-LocalAsrHealth 8781 | ConvertTo-Json -Compress
} catch {
    Stop-LocalAsr
    throw
}
