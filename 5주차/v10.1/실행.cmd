@echo off
chcp 65001 >nul
set "PNT_PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PNT_PYTHON%" set "PNT_PYTHON=%~dp0..\v9\.venv\Scripts\python.exe"
if not exist "%PNT_PYTHON%" set "PNT_PYTHON=%~dp0..\..\4주차\v8.3\.venv\Scripts\python.exe"
if not exist "%PNT_PYTHON%" set "PNT_PYTHON=%~dp0..\..\4주차\v8.2\.venv\Scripts\python.exe"
if not exist "%PNT_PYTHON%" (
    echo Run the installation script first.
    pause
    exit /b 1
)
"%PNT_PYTHON%" -B -X utf8 "%~dp0프로그램\launch.py" %*
if errorlevel 1 (
    pause
    exit /b 1
)
