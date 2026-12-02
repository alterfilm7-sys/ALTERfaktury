@echo off
chcp 65001 >nul
title ALTERfaktury - instalacja
cd /d "%~dp0"

set "PY="
py -3 -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

%PY% "%~dp0instaluj.py"
echo.
pause
exit /b

:nopython
echo Nie znalazlem Pythona 3.10 lub nowszego.
echo.
echo Zainstaluj go jednym poleceniem (wklej w okno Terminala):
echo     winget install Python.Python.3.12
echo albo pobierz z https://www.python.org/downloads/ i zaznacz "Add python.exe to PATH".
echo Potem uruchom INSTALUJ.bat jeszcze raz.
echo.
pause
