[CmdletBinding()]
param(
    [string]$Root,
    [Parameter(Mandatory=$true)][string]$UserSid
)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'runtime-root.ps1')
$Root = Get-VoiceRuntimeRoot $Root
$taskName='RimeQwenVoice-Boot'
$me=[Security.Principal.WindowsIdentity]::GetCurrent()
if ($me.User.Value -ne $UserSid) {throw 'Use the ASR owner account for setup'}
if (!([Security.Principal.WindowsPrincipal]::new($me)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Windows administrator approval required for a boot trigger'
}
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    throw 'A boot task with this name already exists. No changes made.'
}
$launcher = Join-Path $PSScriptRoot 'hk.ps1'
foreach ($path in @($launcher, "$Root\boot\runtime\python.exe", "$Root\boot\mobile.sha256", "$Root\relay\config.json")) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) {throw 'Missing startup files'}
}
$principal=New-ScheduledTaskPrincipal -UserId $me.Name -LogonType S4U -RunLevel Limited
$trigger=New-ScheduledTaskTrigger -AtStartup
$trigger.Delay='PT10S'
$settings=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 4 -RestartInterval (New-TimeSpan -Minutes 1)
$action=New-ScheduledTaskAction -Execute "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" -WorkingDirectory $PSScriptRoot -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -File "{0}" -Action Start -Boot -Root "{1}"' -f $launcher,$Root)
Register-ScheduledTask -TaskName $taskName -TaskPath '\' -Principal $principal -Trigger $trigger -Settings $settings -Action $action -Description 'Start the Qwen3-ASR model and SSH relay without an interactive login.' | Out-Null
