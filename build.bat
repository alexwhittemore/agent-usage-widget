@echo off
rem Builds dist\ClaudeUsageMeter.exe. Needs Python 3.9+ on PATH; installs PyInstaller if missing.
cd /d "%~dp0"
python -m PyInstaller --version >nul 2>&1 || python -m pip install --user pyinstaller || exit /b 1
python -m PyInstaller --noconfirm --clean --workpath build --distpath dist ClaudeUsageMeter.spec || exit /b 1
echo.
echo Built dist\ClaudeUsageMeter.exe
