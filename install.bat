@echo off
setlocal
cd /d "%~dp0"
python -c "import sys; assert sys.version_info >= (3,11), 'Python 3.11 or later is required'" || exit /b 1
python -m venv .venv || exit /b 1
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --no-deps -e . || exit /b 1
echo Installed Tela Hub. Run tela_hub.bat to open the UI.
