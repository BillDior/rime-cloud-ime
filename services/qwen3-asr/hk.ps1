[CmdletBinding()]
param(
    [ValidateSet('Start','Stop','Status','Restart','Verify','Refresh','Enroll')]
    [string]$Action='Status',
    [string]$Root,
    [switch]$StopModel,
    [switch]$Boot
)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'runtime-root.ps1')
$Root = Get-VoiceRuntimeRoot $Root
$folder = Join-Path $Root 'relay'
$py = Join-Path $Root 'venv\Scripts\python.exe'
$standalone = Join-Path $Root 'boot\runtime\python.exe'
$verifier = Join-Path $Root 'boot\mobile.sha256'
if ($Boot) { $py = $standalone }
$relay = Join-Path $PSScriptRoot 'relay.py'
$localScript = Join-Path $PSScriptRoot 'local.ps1'
$state = Join-Path $folder 'state.json'
$config = Join-Path $folder 'config.json'
$probe = Join-Path $folder 'probe.json'
$halt = Join-Path $folder 'stop'

function Get-VoiceRelay {
    if (!(Test-Path -LiteralPath $state)) {return}
    $value = Get-Content -Raw -LiteralPath $state -Encoding UTF8 | ConvertFrom-Json
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($value.pid)"
    if (!$p -or $p.Name -notlike 'python*.exe') {return}
    if ($p.CommandLine) {
        if ($p.CommandLine.Contains($relay)) {return $value}
    } elseif ($value.boot -and $p.SessionId -eq 0) {
        # Interactive sessions cannot read the S4U process command line.
        $socket=Get-NetTCPConnection -State Listen -LocalAddress '127.0.0.1' -LocalPort 18783 -OwningProcess $value.pid -ErrorAction SilentlyContinue
        if ($socket) {return $value}
    }
}
function Set-VoiceRelayFlag([string]$Name) {
    New-Item -ItemType File -Path (Join-Path $folder $Name) -Force | Out-Null
}

if ($Action -eq 'Enroll') {
    & $py -B (Join-Path $PSScriptRoot 'voice_keys.py')
    if ($LASTEXITCODE -ne 0) {throw 'Enrollment failed'}
    return
}
if ($Action -in 'Stop','Restart') {
    if (Get-VoiceRelay) {
        Set-VoiceRelayFlag 'stop'
        for ($i=0; $i -lt 25 -and (Test-Path -LiteralPath $state); $i++) {
            Start-Sleep -Seconds 1
        }
        if (Get-VoiceRelay) {throw 'Relay shutdown timed out'}
    }
    if ($StopModel) {& $localScript -Root $Root -Action Stop}
    if ($Action -eq 'Stop') {return}
}
if ($Action -in 'Start','Restart') {
    if (!(Test-Path -LiteralPath $config -PathType Leaf)) {throw "Missing $config"}
    if (!$Boot -and $Action -eq 'Start' -and (Test-Path -LiteralPath $verifier)) {
        # The logon fallback may run before the boot delay expires or while
        # the model is still loading. Let the noninteractive task finish first.
        $main = Get-ScheduledTask -TaskName 'RimeQwenVoice-Boot' -ErrorAction SilentlyContinue
        if ($main -and $main.State -ne 'Disabled') {
            $uptime=((Get-Date)-(Get-CimInstance Win32_OperatingSystem).LastBootUpTime).TotalSeconds
            if ($uptime -lt 16) {Start-Sleep -Seconds ([int](17-$uptime))}
            for ($i=0; $i -lt 60; $i++) {
                if ((Get-ScheduledTask -TaskName 'RimeQwenVoice-Boot').State -ne 'Running') {break}
                Start-Sleep -Seconds 2
            }
        }
    }
    if ($Boot -and (!(Test-Path -LiteralPath $standalone) -or !(Test-Path -LiteralPath $verifier))) {
        throw 'Boot runtime or mobile verifier is missing'
    }
    & $localScript -Root $Root -Action Start -Boot:$Boot
    if (!(Get-VoiceRelay)) {
        if (18783 -in [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port) {
            throw 'Local voice relay port is occupied'
        }
        if (Test-Path -LiteralPath $halt) {Remove-Item -LiteralPath $halt}
        $relayArgs=@('-B','-X','utf8',"""$relay""","""$folder""")
        if ($Boot) { $relayArgs += '--boot' }
        $proc = Start-Process -WindowStyle Hidden -WorkingDirectory $PSScriptRoot -FilePath $py -ArgumentList $relayArgs -PassThru
        for ($i=0; $i -lt 40; $i++) {
            if ($proc.HasExited) {throw "Voice relay exited with code $($proc.ExitCode)"}
            Start-Sleep -Seconds 1
            if ((Get-VoiceRelay).ssh_pid) {break}
        }
    }
}
if ($Action -eq 'Refresh') {
    if (Test-Path -LiteralPath $standalone) {
        & $py -B $relay boot-verifier $verifier
        if ($LASTEXITCODE -ne 0) {throw 'Cannot refresh the mobile verifier'}
    }
    if (!(Get-VoiceRelay)) {Write-Output 'Relay offline. Start it to load the new settings.'; return}
    $old=(Get-VoiceRelay).updated
    Set-VoiceRelayFlag 'refresh'
    for ($i=0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 1
        if (!(Test-Path -LiteralPath (Join-Path $folder 'refresh')) -and (Get-VoiceRelay).updated -gt $old) {break}
    }
}
if ($Action -eq 'Verify') {
    if (!(Get-VoiceRelay)) {throw 'Voice relay is offline'}
    $prev = if (Test-Path -LiteralPath $probe) {(Get-Item -LiteralPath $probe).LastWriteTimeUtc} else {[datetime]::MinValue}
    Set-VoiceRelayFlag 'verify'
    for ($i=0; $i -lt 180; $i++) {
        Start-Sleep -Seconds 1
        if (!(Test-Path -LiteralPath $probe) -or (Get-Item -LiteralPath $probe).LastWriteTimeUtc -le $prev) {continue}
        $result = Get-Content -LiteralPath $probe -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($result.phase -notin 'passed','failed') {continue}
        $result | ConvertTo-Json -Depth 5
        if ($result.phase -ne 'passed' -or $result.no_key -ne 401 -or $result.wrong_key -ne 401 -or $result.revoked -ne 401) {
            throw 'Voice relay verification failed'
        }
        return
    }
    throw 'Timed out waiting for verification'
}
$current=Get-VoiceRelay
if ($current) {$current | ConvertTo-Json -Compress} else {Write-Output 'Relay offline'}
& $localScript -Root $Root -Action Status
