@echo off
chcp 65001 >nul
cd /d "%~dp0"
call _python.bat
if not defined PY set PY=python
echo Evaluating PickFill with local Ollama models (a few minutes; keep Ollama running)...
%PY% ml\eval_llm.py --models llama3.1 gemma4:12b
pause
