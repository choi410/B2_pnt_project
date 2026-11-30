@echo off
chcp 65001 >nul
rem PNT v8 서비스(8780)와 llama.cpp 엔진(4B 8786, 브리핑 27B 8787)을 끕니다.
echo 실행 중인 서비스와 AI 엔진을 끕니다...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ids = Get-NetTCPConnection -LocalPort 8780,8786,8787 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; if ($ids) { foreach ($id in $ids) { $p = Get-Process -Id $id -ErrorAction SilentlyContinue; if ($p) { Write-Host ('  stop: ' + $p.ProcessName + ' (PID ' + $id + ')'); Stop-Process -Id $id -Force } } } else { Write-Host '  no running server' }"
echo 완료했습니다. 다시 켜려면 실행.cmd를 여세요.
pause
