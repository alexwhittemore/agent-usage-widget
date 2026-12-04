@echo off
rem Runs the meter from source without a console window (needs Python 3.9+).
where pythonw >nul 2>&1 && (start "" pythonw "%~dp0claude_usage_widget.py" & exit /b)
where pyw >nul 2>&1 && (start "" pyw "%~dp0claude_usage_widget.py" & exit /b)
echo Python was not found. Use dist\ClaudeUsageMeter.exe instead, or install Python 3.
pause
