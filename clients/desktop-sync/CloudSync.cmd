@echo off
setlocal
pushd "%~dp0" || exit /b 1
where py.exe >nul 2>&1
if errorlevel 1 (
    python -Es cloud.py ui
) else (
    py -3 -Es cloud.py ui
)
if errorlevel 1 (
    echo Please install Python 3.12 or newer with Tcl/Tk. See README.md.
    pause
    popd
    exit /b 1
)
popd
