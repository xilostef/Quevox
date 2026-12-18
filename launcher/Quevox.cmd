@echo off
rem Start Quevox from this checkout without a console window (first run sets everything up).
set "ROOT=%~dp0.."
if not exist "%ROOT%\.venv\Scripts\pythonw.exe" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" || (pause & exit /b 1)
)
start "" /D "%ROOT%" "%ROOT%\.venv\Scripts\pythonw.exe" -m quevox gui %*
