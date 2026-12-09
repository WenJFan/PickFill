@rem Pick the Python to use: the one install.bat used, then the active conda/venv, then the py launcher, then python on PATH.
set PY=
if exist "%~dp0.python_path" (
  set /p PYEXE=<"%~dp0.python_path"
  call set PY="%%PYEXE%%"
)
if defined PY if not exist %PY% set PY=
if not defined PY if defined CONDA_PREFIX if exist "%CONDA_PREFIX%\python.exe" set PY="%CONDA_PREFIX%\python.exe"
if not defined PY if defined VIRTUAL_ENV if exist "%VIRTUAL_ENV%\Scripts\python.exe" set PY="%VIRTUAL_ENV%\Scripts\python.exe"
if not defined PY where py >nul 2>nul && set PY=py -3
if not defined PY where python >nul 2>nul && set PY=python
