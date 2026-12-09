@echo off
cd /d "%~dp0"
call _python.bat
if not defined PY set PY=python
%PY% pickfill\find_pythonw.py > "%TEMP%\pickfill_pyw.txt"
set /p PYW=<"%TEMP%\pickfill_pyw.txt"
start "" "%PYW%" "%~dp0pickfill\app.py"
