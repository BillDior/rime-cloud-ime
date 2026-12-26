@echo off
setlocal
echo Private dashboard via SSH. Close this window to disconnect.
powershell.exe -NoProfile -Command "$target = Read-Host 'SSH alias or user@host'; $sock = Read-Host 'Absolute server socket path (default /var/lib/rime-admin/control.sock)'; if (!$sock) { $sock = '/var/lib/rime-admin/control.sock' }; if ($target -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_.@-]*$' -or $sock -notmatch '^/[a-zA-Z0-9_./-]+$') { throw 'Invalid host or socket path' }; Write-Host 'Open http://127.0.0.1:18781/ after SSH connects. Press Ctrl+C to stop.'; ssh.exe -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -NT -L ('127.0.0.1:18781:'+$sock) $target; exit $LASTEXITCODE"
if errorlevel 1 pause
