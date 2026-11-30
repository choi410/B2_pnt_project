@echo off
chcp 65001 >nul
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Run the installation script first.
    pause
    exit /b 1
)
rem llama.cpp 엔진과 GGUF 모델을 내려받습니다. GPU 메모리가 28GB 이상이면 브리핑용 Qwen3.6-27B까지 받습니다.
"%~dp0.venv\Scripts\python.exe" -B -X utf8 "%~dp0프로그램\b2-model\install_engine.py" %*
pause
