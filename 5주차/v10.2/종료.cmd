@echo off
chcp 65001 >nul
setlocal
set "STOPPED="
rem 8792: PNT v10 service, 8793: llama.cpp engine
for %%P in (8792 8793) do call :stop %%P
if not defined STOPPED echo PNT v10 server is not running.
timeout /t 3 >nul
exit /b 0

:stop
for /f "usebackq" %%I in (`powershell -NoProfile -Command "Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort %1 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue } | Where-Object { $_.ProcessName -in 'python','pythonw','llama-server' } | Select-Object -ExpandProperty Id -Unique"`) do (
    taskkill /PID %%I /T /F >nul 2>&1 && (
        echo Stopped port %1 ^(PID %%I^).
        set "STOPPED=1"
    )
)
exit /b
