@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || goto missing
if not exist kit.py (
    popd
    goto missing
)

for %%P in ("py -3" "python" "python3") do (
    %%~P -I -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
    if not errorlevel 1 (
        set "runner=%%~P"
        goto ready
    )
)
popd
echo Context Kit needs Python 3.10 or newer.
echo Download it from https://www.python.org/downloads/
echo Check "Add Python to PATH" during install, then run this again.
pause
exit /b 1

:missing
echo Cannot find kit.py. Extract the entire Context Kit folder and try again.
pause
exit /b 1

:ready
if not exist "private\settings.json" (
    popd
    echo Nothing to update yet. Open Start.bat first.
    pause
    exit /b 1
)
%runner% kit.py update --workspace
set "result=%errorlevel%"
popd
if not "%result%"=="0" echo Context Kit stopped with exit code %result%. Check the message above.
pause
exit /b %result%
