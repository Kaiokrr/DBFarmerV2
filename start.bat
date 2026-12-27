@echo off
setlocal
title DBFarmer by Kaiokrr
color 0D
chcp 65001 >nul

rem Work from this folder, even from a shortcut or as administrator
cd /d "%~dp0"

rem "python" can be the Microsoft Store shortcut, which runs nothing: test it
set "PY=python"
%PY% -c "import sys" >nul 2>nul
if not errorlevel 1 goto run
set "PY=py -3"
%PY% -c "import sys" >nul 2>nul
if not errorlevel 1 goto run
echo.
echo  Python was not found.
echo  Install it from https://www.python.org/downloads/
echo  and tick "Add python.exe to PATH" on the first screen.
echo.
pause
exit /b 1

:run
rem One line on purpose: Windows reads this file line by line while it runs, and an
rem update can replace it. After this line, nothing is read from it any more.
%PY% menu.py & exit /b
