"""Launch the v10 presentation workspace on loopback."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import urllib.request
import time
import webbrowser


ROOT = Path(__file__).resolve().parent
SERVICE = ROOT / 'b2-service'
MODEL_CODE = ROOT / 'b2-model'
LOCAL_MODELS = MODEL_CODE / 'models'
TEAM_ROOT = ROOT.parent.parent.parent
SHARED_MODELS = (
    TEAM_ROOT / '5주차' / 'v9' / '프로그램' / 'b2-model' / 'models',
    TEAM_ROOT / '4주차' / 'v8.3' / '프로그램' / 'b2-model' / 'models',
    TEAM_ROOT / '4주차' / 'v8.2' / '프로그램' / 'b2-model' / 'models',
    TEAM_ROOT.parent / '결과' / 'v4.2' / '프로그램' / 'b2-model' / 'models',
)
MODEL_FILES = Path(os.environ.get('PNT_MODEL_DIR') or
                   next((path for path in (LOCAL_MODELS, *SHARED_MODELS)
                         if (path / 'base' / 'config.json').is_file()), LOCAL_MODELS)).expanduser().resolve()
DATA = SERVICE / 'data' / 'v10'
HOST = '127.0.0.1'
PORT = 8792
URL = f'http://{HOST}:{PORT}'
# One llama.cpp engine (Qwen3.5-9B) answers both the chatbot and the meeting-minutes analysis.
# Without b2-model/llama-cpp/llama-server.exe or the GGUF file the service runs the packaged
# model in-process as before.
ENGINE_DIR = Path(os.environ.get('PNT_ENGINE_DIR') or MODEL_CODE / 'llama-cpp').expanduser().resolve()


def engine_model():
    from work.v3.llama_chat import MODEL_FILE
    return Path(os.environ.get('PNT_ENGINE_MODEL_PATH') or MODEL_FILES / 'gguf' / MODEL_FILE).expanduser().resolve()


def running():
    try:
        with urllib.request.urlopen(URL + '/api/package-info', timeout=1) as response:
            info = json.load(response)
        return info.get('version') == '10.0.0' and Path(info.get('service_root', '')).resolve() == SERVICE
    except (OSError, ValueError):
        return False


def start_engine():
    """The engine's URL, or '' when it is not installed or did not start."""
    sys.path.insert(0, str(SERVICE))
    from work.v3.llama_chat import start_engine as start_llama
    try:
        return start_llama(ENGINE_DIR, engine_model(), DATA / 'engine.log')
    except RuntimeError as error:
        print(f'{error} 모델을 서비스 안에서 직접 실행합니다.', file=sys.stderr)
        return ''


def environment():
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(('B2_', 'SMTP_'))}
    env.pop('PYTHONHOME', None)
    env.update(
        PYTHONUTF8='1', PYTHONPATH=str(MODEL_CODE),
        B2_DEMO_MODE='1', B2_INCLUDE_SAMPLE='1', B2_STAGE_LOCAL='1', B2_TEAM_PORT=str(PORT),
        B2_TEAM_DATA_DIR=str(DATA), B2_DATABASE=str(DATA / 'meetings.sqlite3'),
        B2_ANALYSIS_CACHE_DIR=str(DATA / 'analysis-cache'), B2_MODEL_RESULTS=str(DATA / 'model-results'),
        B2_MODEL_BASE=str(MODEL_FILES / 'base'),
        B2_EMBEDDING_MODEL_DIR=str(MODEL_FILES / 'multilingual-e5-small'),
        B2_LLAMA_DISABLE='1', B2_CHAT_SEMANTIC='0', B2_CHAT_SHIPMENT_INTENT='1', B2_CHAT_GENERAL='1',
        B2_CHAT_SIMILAR_CASES='1',
        MAIL_MODE='console',
    )
    if os.environ.get('B2_ENGINE_API_KEY'):
        env['B2_ENGINE_API_KEY'] = os.environ['B2_ENGINE_API_KEY']
    DATA.mkdir(parents=True, exist_ok=True)
    engine = start_engine()
    if engine:
        # The 9B model has its own vocabulary, so the analysis talks to it with chat messages.
        env.update(B2_ENGINE_URL=engine, B2_CHAT_ENGINE_URL=engine, B2_ENGINE_MODE='chat')
        env['B2_ENGINE_MODEL'] = engine_model().name   # analysis cache key: a model swap re-analyses
    return env


def start():
    with socket.socket() as sock:
        if sock.connect_ex((HOST, PORT)) == 0:
            raise RuntimeError(f'{PORT} 포트를 다른 서비스가 사용 중입니다.')
    DATA.mkdir(parents=True, exist_ok=True)
    log = DATA / 'server.log'
    env = environment()
    with log.open('a', encoding='utf-8') as stream:
        process = subprocess.Popen(
            [sys.executable, '-B', '-X', 'utf8', '-m', 'uvicorn', 'work.v3.server:app',
             '--host', HOST, '--port', str(PORT), '--no-proxy-headers', '--no-access-log'],
            cwd=SERVICE, env=env, stdout=stream, stderr=stream,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    for _ in range(60):
        if running():
            return
        if process.poll() is not None:
            break
        time.sleep(.5)
    if process.poll() is None:
        process.terminate()
    raise RuntimeError(f'v10을 시작하지 못했습니다. {log}를 확인해 주세요.')


def main():
    if not running():
        start()
    print(f'PNT v10 실행 완료: {URL}')
    if '--no-browser' not in sys.argv:
        webbrowser.open(URL)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
