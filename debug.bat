@echo off
chcp 65001 >nul
title PickFill debug log
cd /d "%~dp0"
call _python.bat
if not defined PY set PY=python
echo PickFill debug mode: this window shows the field it detected, the windows it read, OCR time per window and the values found. Close the window to quit.
echo (If PickFill is already running in the tray, right-click its tray icon and choose Quit first.)
%PY% pickfill\app.py --debug
pause
