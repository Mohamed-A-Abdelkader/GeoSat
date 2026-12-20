@echo off
setlocal
cd /d "%~dp0"
echo GeoSat 1.0.14 - source verification
echo Requires Python 3.12 x64 and Internet for package installation.
echo This creates a separate .validation-env in this folder.
py -3.12 -m venv .validation-env
if errorlevel 1 goto failed
".validation-env\Scripts\python.exe" -m pip install -r requirements-test.txt
if errorlevel 1 goto failed
".validation-env\Scripts\python.exe" -B validation\check_source.py
if errorlevel 1 goto failed
echo Review validation-summary.txt before sharing it.
pause
exit /b 0
:failed
echo Validation incomplete. Check the message above. Do not share private paths or credentials.
pause
exit /b 1
