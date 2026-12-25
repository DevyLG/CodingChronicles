@echo off
rem Builds StellarGames.exe from the source in this folder.
cd /d "%~dp0"
if not exist .venv py -m venv .venv || goto failed
.venv\Scripts\python -m pip install -q -r requirements.txt pyinstaller || goto failed
.venv\Scripts\python -m PyInstaller --noconfirm StellarGames.spec || goto failed
copy /y dist\StellarGames.exe StellarGames.exe || goto failed
echo Done. StellarGames.exe is ready.
pause
exit /b 0
:failed
echo The build didn't finish. The error is above.
pause
exit /b 1
