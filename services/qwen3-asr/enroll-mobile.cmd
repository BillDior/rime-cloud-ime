@echo off
setlocal
echo Choose a random 32-64 character key in your password manager.
echo Use letters and digits. Save the same key for the phone.
powershell.exe -NoProfile -File "%~dp0hk.ps1" -Action Enroll
if errorlevel 1 goto failed
powershell.exe -NoProfile -File "%~dp0hk.ps1" -Action Start
if errorlevel 1 goto failed
powershell.exe -NoProfile -File "%~dp0hk.ps1" -Action Refresh
if errorlevel 1 goto failed
echo Check for key status "ready" above.
pause
exit /b 0
:failed
echo Enrollment or startup failed. Check the voice relay status.
pause
exit /b 1
