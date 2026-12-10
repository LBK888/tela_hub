@echo off
setlocal
set "TELA_HUB_HOME=%~dp0"
set "PYTHONPATH=%~dp0tools;%PYTHONPATH%"
set PYTHONUTF8=1
if exist "%~dp0.venv\Scripts\python.exe" (set "HUB_PYTHON=%~dp0.venv\Scripts\python.exe") else (set "HUB_PYTHON=python")
if defined TELA_HUB_PYTHON set "HUB_PYTHON=%TELA_HUB_PYTHON%"
"%HUB_PYTHON%" -m tela_hub %*
exit /b %errorlevel%
