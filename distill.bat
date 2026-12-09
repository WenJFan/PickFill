@echo off
chcp 65001 >nul
cd /d "%~dp0"
call _python.bat
if not defined PY set PY=python
echo Asking the local llama3.1 model to write field labels (about 30-60 minutes; you can stop it and it resumes next time)...
%PY% ml\distill_gen.py --model llama3.1
pause
