@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "ADB=adb.exe"
if exist "platform-tools\adb.exe" set "ADB=%CD%\platform-tools\adb.exe"
if exist "adb.exe" set "ADB=%CD%\adb.exe"
if not exist "trime-zrm17-v14-arm64.apk" goto noapk
"%ADB%" version >nul 2>&1
if errorlevel 1 goto noadb
"%ADB%" devices -l
echo Checking the USB phone. Please accept the USB debugging prompt on the phone.
"%ADB%" -d get-state | findstr /x "device" >nul
if errorlevel 1 goto nodevice
"%ADB%" -d shell getprop ro.product.model
echo Installing the separate ZRM17 keyboard. Approve the installation on your phone if asked.
"%ADB%" -d install -r "trime-zrm17-v14-arm64.apk"
if errorlevel 1 goto failed
"%ADB%" -d shell am start -n com.osfans.trime.bibi.zrm17/com.osfans.trime.ui.main.MainActivity
if errorlevel 1 goto failed
echo Installed. Finish keyboard setup on the phone. See START.md for X-ASR.
popd
pause
exit /b 0
:noadb
echo ADB not found. Put Google's platform-tools folder next to install.cmd.
goto failed
:noapk
echo Extract the full ZIP before running install.cmd.
goto failed
:nodevice
echo No single authorized USB device. Check the cable or use the serial in START.md.
:failed
echo Stopped. Do not uninstall or clear the existing keyboard.
popd
pause
exit /b 1
