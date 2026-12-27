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
if not errorlevel 1 goto menu
set "PY=py -3"
%PY% -c "import sys" >nul 2>nul
if not errorlevel 1 goto menu
echo.
echo  Python was not found.
echo  Install it from https://www.python.org/downloads/
echo  and tick "Add python.exe to PATH" on the first screen.
echo.
pause
exit /b 1

:menu
cls
echo.
echo  ==========================================
echo   DBFarmer - story farmer for BlueStacks 5
echo   Made by Kaiokrr
echo   github.com/Kaiokrr/DBFarmerV2
echo  ==========================================
echo.
echo   [1] Install
echo   [2] Capture and test the buttons
echo   [3] Launch the bot
echo   [4] Open the GitHub page
echo   [5] Quit
echo.
set "choice="
set /p "choice=  Choice (1-5): "

if "%choice%"=="1" goto install
if "%choice%"=="2" goto capture
if "%choice%"=="3" goto launch
if "%choice%"=="4" goto github
if "%choice%"=="5" exit /b 0
goto menu

:install
cls
%PY% install.py
echo.
pause
goto menu

:capture
cls
%PY% capture.py
if errorlevel 1 pause
goto menu

:launch
cls
%PY% main.py
echo.
pause
goto menu

:github
start "" "https://github.com/Kaiokrr/DBFarmerV2"
goto menu
