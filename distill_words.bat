@echo off
chcp 65001 >nul
cd /d "%~dp0"
call _python.bat
if not defined PY set PY=python
echo Asking the local llama3.1 model for keywords (about 5-15 minutes; you can stop it and it resumes next time)...
%PY% ml\distill_words.py --model llama3.1
pause
