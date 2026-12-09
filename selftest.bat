@echo off
chcp 65001 >nul
cd /d "%~dp0"
call _python.bat
if not defined PY set PY=python
%PY% pickfill\selftest.py
pause
