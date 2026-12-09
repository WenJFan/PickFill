@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist .python_path del .python_path
call _python.bat
if not defined PY (
  echo Python was not found. Run this file from "Anaconda Prompt", or install Python 3.9+ from python.org first.
  pause & exit /b 1
)
%PY% -c "import sys; assert sys.version_info >= (3, 9)" 2>nul || (
  echo Python 3.9 or newer is needed. Found:
  %PY% --version
  pause & exit /b 1
)
echo Using Python:
%PY% -c "import sys; print(sys.version.split()[0], sys.executable)"
%PY% -c "import sys; print(sys.executable)" > .python_path
echo.
echo [1/3] Installing uiautomation, pystray, Pillow ...
%PY% -m pip install -r requirements.txt || (echo Installation failed; see the error above. & pause & exit /b 1)
echo.
echo [2/3] Installing the Python bindings for the built-in Windows OCR ...
%PY% -m pip install -r requirements-ocr.txt || %PY% -m pip install winsdk || (echo Installing the OCR bindings failed; see the error above. & pause & exit /b 1)
echo.
echo [3/3] Testing value detection ...
%PY% tests\test_detect.py
echo.
echo Done. Double-click start.bat to run PickFill. The first time, double-click selftest.bat to see what it can read.
pause
