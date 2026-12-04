"""Native llama.cpp transport for the chatbot's text and structured calls."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import socket
import subprocess
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler


MODEL_FILE = os.environ.get('PNT_ENGINE_MODEL') or 'Qwen3.5-9B-Q8_0.gguf'
HOST = '127.0.0.1'
PORT = int(os.environ.get('PNT_ENGINE_PORT') or 8793)
URL = f'http://{HOST}:{PORT}'
# Chat prompts stay within the 4,096-token budget they were tuned for. The engine itself runs
# with a larger context so the same 9B engine also serves meeting-minutes analysis.
CONTEXT_TOKENS = 4096
ENGINE_CONTEXT = 32768
ENGINE_SLOTS = 2
THINKING_OFF = {'enable_thinking': False}
LOCAL_HTTP = build_opener(ProxyHandler({}))


def _request(url, path, payload=None, *, timeout=5):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    headers = {'Content-Type': 'application/json'}
    key = os.environ.get('B2_ENGINE_API_KEY', '').strip()
    if key:
        headers['Authorization'] = f'Bearer {key}'
    request = Request(url + path, data=data, headers=headers)
    try:
        with LOCAL_HTTP.open(request, timeout=timeout) as response:
            return json.load(response)
    except (OSError, ValueError) as exc:
        raise RuntimeError('9B 모델 서버에 응답을 요청하지 못했습니다. 잠시 후 다시 시도해 주세요.') from exc


@dataclass(frozen=True)
class LlamaChat:
    url: str
    model_id: str
    context_tokens: int

    @classmethod
    def connect(cls, url):
        endpoint = urlsplit(url)
        if (endpoint.scheme != 'http' or endpoint.hostname not in ('127.0.0.1', 'localhost', '::1')
                or not endpoint.port or endpoint.username or endpoint.password or endpoint.path
                or endpoint.query or endpoint.fragment):
            raise ValueError('챗봇 모델 주소는 로컬 llama.cpp 서버여야 합니다.')
        response = _request(url, '/v1/models')
        for model in response.get('data', []):
            model_id = model.get('id', '')
            names = [model_id, *model.get('aliases', [])]
            meta = model.get('meta', {})
            if (any(name.replace(chr(92), '/').split('/')[-1] == MODEL_FILE for name in names)
                    and meta.get('n_ctx', 0) >= CONTEXT_TOKENS):
                return cls(url, model_id, CONTEXT_TOKENS)
        raise RuntimeError(f'모델 서버에서 {MODEL_FILE} 설정을 확인하지 못했습니다.')

    def count_input(self, messages):
        template = _request(self.url, '/apply-template',
                            {'messages': messages, 'chat_template_kwargs': THINKING_OFF})
        tokens = _request(self.url, '/tokenize',
                          {'content': template['prompt'], 'add_special': True, 'parse_special': True})
        return len(tokens['tokens'])

    def input_limit(self, max_tokens):
        return self.context_tokens - max_tokens - 8

    def generate(self, messages, *, schema, max_tokens, timeout):
        payload = {
            'model': self.model_id, 'messages': messages, 'max_tokens': max_tokens,
            'temperature': 0, 'top_k': 1, 'cache_prompt': False,
            'chat_template_kwargs': THINKING_OFF,
        }
        if schema is not None:
            payload['response_format'] = {'type': 'json_schema',
                                          'json_schema': {'name': 'chat_result', 'strict': True, 'schema': schema}}
        result = _request(self.url, '/v1/chat/completions', payload, timeout=timeout)
        try:
            choice = result['choices'][0]
            text = choice['message']['content'].strip()
            ended = choice['finish_reason'] == 'stop'
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ValueError('모델 서버의 응답 형식을 확인하지 못했습니다.') from exc
        if not text:
            raise ValueError('모델 서버에서 비어 있는 답변을 받았습니다.')
        return text, ended


def configured_engine():
    endpoint = os.environ.get('B2_CHAT_ENGINE_URL', '').strip()
    return LlamaChat.connect(endpoint.rstrip('/')) if endpoint else None


def _has_lora(url, lora):
    import json as _json, urllib.request as _req
    try:
        with _req.urlopen(url + '/lora-adapters', timeout=3) as r:
            return any(Path(x.get('path', '')).name == Path(lora).name for x in _json.load(r))
    except Exception:
        return False


def start_engine(engine_dir, model, log_path):
    """The engine's URL. An engine already answering on the port is reused (one copy of the
    model in GPU memory). Raises RuntimeError when it is not installed or did not start."""
    lora = os.environ.get('PNT_ENGINE_LORA', '').strip()   # v10.2 재학습 어댑터(없으면 원래 모델)
    with socket.socket() as sock:
        in_use = sock.connect_ex((HOST, PORT)) == 0
    if in_use:
        LlamaChat.connect(URL)
        if lora and not _has_lora(URL, lora):
            raise RuntimeError(f'{PORT} 포트의 엔진에 어댑터 {Path(lora).name} 가 붙어 있지 않습니다. 다른 PNT_ENGINE_PORT 를 쓰세요.')
        return URL

    exe = engine_dir / 'llama-server.exe'
    if not exe.is_file() or not model.is_file():
        raise RuntimeError(f'9B 모델 또는 llama.cpp 실행 파일이 없습니다. {exe} / {model}')
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open('w', encoding='utf-8') as stream:
        process = subprocess.Popen(
            [str(exe), '-m', str(model), '-ngl', '99', '-c', str(ENGINE_CONTEXT), '-np', str(ENGINE_SLOTS),
             '--cache-ram', '0', '-fa', 'on', '--reasoning', 'off', '--host', HOST, '--port', str(PORT),
             '--no-webui', *(['--lora', lora] if lora else [])],
            cwd=engine_dir, stdout=stream, stderr=stream, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    for _ in range(360):
        if process.poll() is not None:
            break
        try:
            LlamaChat.connect(URL)
            return URL
        except RuntimeError:
            time.sleep(.5)
    if process.poll() is None:
        process.terminate()
    raise RuntimeError(f'9B 모델 서버를 시작하지 못했습니다. {log_path}')
