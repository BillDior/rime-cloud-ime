"""Opt-in per-user background jobs. No service or administrator access needed."""
from __future__ import annotations

import os
from pathlib import Path
import plistlib
import subprocess
import sys

from local_state import atomic, state_dir
from rime_cloud import CloudError

# For a zipapp, launch the archive itself, never an internal module path.
ENTRY = Path(getattr(__loader__, "archive", Path(__file__).with_name("cloud.py"))).resolve()
LABEL = "org.rime.cloud-ime.sync"
WINDOWS = r"""
$ErrorActionPreference = 'Stop'
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$task = 'RimeCloudIME-Sync-' + $sid
$argsPrefix = if ($env:RIME_CLOUD_ENTRY) { '-Es "' + $env:RIME_CLOUD_ENTRY + '" ' } else { '' }
if ($env:RIME_CLOUD_ACTION -eq 'links') {
    $dir = Join-Path ([Environment]::GetFolderPath('Programs')) '云词输入法'
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    $shell = New-Object -ComObject WScript.Shell
    foreach ($link in @(@('云词库设置','ui'), @('立即同步云词库','sync --show'))) {
        $file = $shell.CreateShortcut((Join-Path $dir ($link[0]+'.lnk')))
        $file.TargetPath = $env:RIME_CLOUD_PROGRAM
        $file.Arguments = $argsPrefix + $link[1]
        $file.WorkingDirectory = Split-Path -Parent $env:RIME_CLOUD_PROGRAM
        $file.Save()
    }
} elseif ($env:RIME_CLOUD_ACTION -eq 'on') {
    $action = New-ScheduledTaskAction -Execute $env:RIME_CLOUD_PROGRAM -Argument ($argsPrefix + 'tick')
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(30) -RepetitionInterval (New-TimeSpan -Minutes 30)
    $principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Settings $settings -Trigger $trigger -Force | Out-Null
} elseif ($env:RIME_CLOUD_ACTION -eq 'off') {
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $task -Confirm:$false
    }
}
"""


def windows_command(action):
    current = Path(sys.executable)
    if getattr(sys, "frozen", False):
        installed = state_dir() / "bin" / "RimeCloudSync.exe"
        if action in ("links", "on") and current.resolve() != installed.resolve():
            installed.parent.mkdir(parents=True, exist_ok=True)
            atomic(installed, current.read_bytes())
        return str(installed), ""
    pythonw = current.with_name("pythonw.exe")
    if action != "off" and not pythonw.is_file():
        raise CloudError("需要安装带 pythonw.exe 的 Python。")
    return str(pythonw), str(ENTRY)


def windows_action(action):
    program, entry = windows_command(action)
    env = dict(os.environ, RIME_CLOUD_PROGRAM=program, RIME_CLOUD_ENTRY=entry,
               RIME_CLOUD_ACTION=action)
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", WINDOWS],
                   env=env, check=True, capture_output=True, timeout=45,
                   creationflags=subprocess.CREATE_NO_WINDOW)


def agent():
    return plistlib.dumps({"Label": LABEL, "ProgramArguments": [sys.executable, "-Es", str(ENTRY), "tick"],
                           "StartInterval": 1800, "ProcessType": "Background"})


def schedule(enabled):
    if sys.platform == "win32":
        windows_action("on" if enabled else "off")
        return
    folder = Path.home() / "Library/LaunchAgents"
    path = folder / (LABEL + ".plist")
    domain = f"gui/{os.getuid()}"

    def ctl(*args, check=True):
        return subprocess.run(["/bin/launchctl", *args], check=check, capture_output=True, timeout=20)

    if ctl("print", f"{domain}/{LABEL}", check=False).returncode == 0:
        ctl("bootout", f"{domain}/{LABEL}")
    if enabled:
        folder.mkdir(exist_ok=True, parents=True)
        atomic(path, agent())
        ctl("bootstrap", domain, str(path))
    else:
        path.unlink(missing_ok=True)
