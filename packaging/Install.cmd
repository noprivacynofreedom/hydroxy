@echo off
setlocal
set "DEST=%LOCALAPPDATA%\Programs\Hydroxy"
set "PY="
py -3 -c "import sys,tkinter; sys.exit(sys.version_info<(3,12))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys,tkinter; sys.exit(sys.version_info<(3,12))" >nul 2>nul && set "PY=python"
if not defined PY goto nopython
if not exist "%~dp0Hydroxy.pyzw" goto notunzipped
if not exist "%DEST%" mkdir "%DEST%"
rem an older Doxy install: keep its settings and data
if exist "%LOCALAPPDATA%\Programs\Doxy\data" if not exist "%DEST%\data" xcopy /e /i /q "%LOCALAPPDATA%\Programs\Doxy\data" "%DEST%\data" >nul
if exist "%LOCALAPPDATA%\Programs\Doxy\config.json" if not exist "%DEST%\config.json" copy /y "%LOCALAPPDATA%\Programs\Doxy\config.json" "%DEST%\" >nul
if exist "%~dp0tun" xcopy /e /i /q /y "%~dp0tun" "%DEST%\tun" >nul
copy /y "%~dp0Hydroxy.pyzw" "%DEST%\" >nul || goto failed
%PY% "%DEST%\Hydroxy.pyzw" --install || goto failed
echo.
echo Hydroxy is in %DEST%
echo It also needs the mihomo core and, for NIC, WireGuard or the TUN service: see README.txt.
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
