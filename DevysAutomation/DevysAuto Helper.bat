@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" DevysAuto.py
) else (
    py DevysAuto.py || pause
)
