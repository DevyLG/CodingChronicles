@echo off
rem Rebuilds Probability.exe in this folder.
cd /d "%~dp0"
py -m pip install -r requirements.txt pyinstaller || goto failed
py -m PyInstaller --noconfirm --distpath . --workpath "%TEMP%\probability-build" Probability.spec || goto failed
echo Done. Open Probability.exe
pause
exit /b 0
:failed
echo The build did not finish. The message above says why.
pause
exit /b 1
