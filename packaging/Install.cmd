@echo off
setlocal
set "DEST=%LOCALAPPDATA%\Programs\Hydroxy"
set "PY="
py -3 -c "import sys,tkinter; sys.exit(sys.version_info<(3,12))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys,tkinter; sys.exit(sys.version_info<(3,12))" >nul 2>nul && set "PY=python"
if not defined PY goto nopython
if not exist "%~dp0Hydroxy.pyzw" goto notunzipped
if not exist "%DEST%" mkdir "%DEST%"
copy /y "%~dp0Hydroxy.pyzw" "%DEST%\" >nul || goto failed
%PY% "%DEST%\Hydroxy.pyzw" --install || goto failed
echo.
echo Hydroxy is in %DEST%
echo It also needs the mihomo core: see README.txt.
echo Open Hydroxy from the Desktop shortcut.
pause
exit /b 0

:nopython
echo Python 3.12 or newer with tkinter was not found.
echo Install it from https://www.python.org/downloads/ then run this again.
pause
exit /b 1

:notunzipped
echo Unzip the whole download first, then run Install.cmd from the unzipped folder.
pause
exit /b 1

:failed
echo Could not install. If Hydroxy is open, quit it and run this again.
pause
exit /b 1
