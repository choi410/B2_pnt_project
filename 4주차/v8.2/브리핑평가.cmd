@echo off
chcp 65001 >nul
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Run the installation script first.
    pause
    exit /b 1
)
rem 처음 합류한 사람용 브리핑: 규칙 방식과 AI를 정답표로 비교합니다. 실행.cmd로 서비스를 켜 둔 상태에서 실행하세요.
echo 평가를 시작합니다. 회의 6건을 처음부터 계산하므로 몇 분 걸릴 수 있습니다.
"%~dp0.venv\Scripts\python.exe" -B -X utf8 "%~dp0프로그램\b2-service\work\v3\evaluate_onboarding.py" %*
pause
