@echo off
setlocal
cd /d "%~dp0"
if not exist ".validation-env\Scripts\python.exe" goto missing
if not exist "runtime\smoke_http_112.py" goto missing
".validation-env\Scripts\python.exe" -X utf8 -B retest_r3.py
pause
exit /b
:missing
echo Put both files next to Check_Windows.cmd in your previously tested R3 folder.
pause
exit /b 1
