@echo off
setlocal DisableDelayedExpansion
title GeoSat 1.0.14
cd /d "%~dp0runtime" || goto :missing_runtime
if not exist "pythonw.exe" goto :missing_runtime
if not exist "app.py" goto :missing_runtime

set "GEOSAT_READY_FILE=%TEMP%\GeoSat-ready-%RANDOM%-%RANDOM%.flag"
if exist "%GEOSAT_READY_FILE%" del /q "%GEOSAT_READY_FILE%" >nul 2>&1
if exist "%GEOSAT_READY_FILE%" goto :ready_file_error

echo Starting GeoSat 1.0.14...
start "" "%~dp0runtime\pythonw.exe" "%~dp0runtime\app.py"
if errorlevel 1 goto :launch_error

for /l %%I in (1,1,45) do (
    if exist "%GEOSAT_READY_FILE%" goto :ready
    timeout /t 1 /nobreak >nul
)
if exist "%GEOSAT_READY_FILE%" goto :ready
echo.
echo ERROR: GeoSat did not confirm startup within 45 seconds.
echo If the interface has not opened, check the startup diagnostic log:
goto :show_log

:ready
del /q "%GEOSAT_READY_FILE%" >nul 2>&1
exit /b 0

:missing_runtime
echo ERROR: The GeoSat runtime or app.py is missing.
echo Extract the complete GeoSat package and keep this launcher next to the runtime folder.
pause
exit /b 2

:ready_file_error
echo ERROR: Unable to prepare the GeoSat startup confirmation file.
echo Check write access to the Windows TEMP folder.
pause
exit /b 3

:launch_error
echo ERROR: Windows could not start GeoSat.
:show_log
echo "%LOCALAPPDATA%\GeoSat\startup-diagnostic.log"
echo.
echo Press any key to close this window.
pause >nul
exit /b 1
