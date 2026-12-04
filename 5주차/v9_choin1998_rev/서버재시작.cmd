@echo off
chcp 65001 >nul
rem 8790 포트의 PNT 서버만 끄고 다시 켭니다 (다른 Python 프로그램은 건드리지 않음).
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8790" ^| findstr "LISTENING"') do taskkill /F /T /PID %%a >nul 2>&1
timeout /t 2 /nobreak >nul
call "%~dp0실행.cmd" --no-browser
