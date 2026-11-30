"""브리핑에 쓸 모델 고르기.

1순위: 브리핑 전용 llama.cpp 엔진(B2_BRIEF_ENGINE_URL, 기본 127.0.0.1:8787)에 올린 큰 모델(예: Qwen3.6-27B).
       생각(thinking) 모드는 요청마다 끄고, JSON 스키마로 답 형식을 강제한다. 다른 기능과 GPU 작업을 나누지 않는다.
2순위: 없으면 기존 4B 경로(local_generation: 4B 엔진 또는 서비스 안 모델)를 AI_LOCK 안에서 쓴다.
"""
import json
import os
import re
import urllib.error
import urllib.request

from work.v3.onboarding import SMALL, parse_json

DEFAULT_URL = 'http://127.0.0.1:8787'
LARGE_BUDGET = 9000   # 글자 수. 큰 엔진은 문맥 16,384토큰으로 띄운다(launch.py).


def brief_url():
    return (os.environ.get('B2_BRIEF_ENGINE_URL') or DEFAULT_URL).rstrip('/')


def engine_ready(url, timeout=2):
    try:
        with urllib.request.urlopen(url + '/health', timeout=timeout) as res:
            return res.status == 200
    except Exception:
        return False


def engine_model(url):
    try:
        with urllib.request.urlopen(url + '/v1/models', timeout=5) as res:
            name = json.load(res)['data'][0]['id']
        return re.sub(r'\.gguf$', '', os.path.basename(str(name))) or 'large'
    except Exception:
        return 'large'


def engine_ask(url):
    def ask(system, payload, schema, max_tokens):
        body = {'messages': [{'role': 'system', 'content': system},
                             {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
                'max_tokens': int(max_tokens), 'temperature': 0, 'top_k': 1, 'stream': False, 'cache_prompt': False,
                'chat_template_kwargs': {'enable_thinking': False},
                'response_format': {'type': 'json_schema', 'json_schema': {'name': 'result', 'schema': schema}}}
        request = urllib.request.Request(url + '/v1/chat/completions', data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                                         headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=600) as res:
                result = json.loads(res.read().decode('utf-8'))
        except urllib.error.HTTPError as error:
            raise ValueError('브리핑 엔진이 요청을 처리하지 못했습니다. ' + error.read().decode('utf-8', 'replace')[:200])
        return parse_json(result['choices'][0]['message'].get('content') or '')
    return ask


def local_ask(lock=None):
    from work.v3 import local_generation
    if not local_generation.available():
        raise ValueError('AI 모델을 사용할 수 없습니다. AI설치.cmd 실행 여부와 GPU를 확인해 주세요.')

    def ask(system, payload, schema, max_tokens):
        messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}]
        if lock is None:
            raw, _ = local_generation.chat(messages, max_tokens, schema)
        else:
            with lock:
                raw, _ = local_generation.chat(messages, max_tokens, schema)
        return parse_json(raw)
    return ask


def select(lock=None):
    """(ask, profile). 큰 엔진이 켜져 있으면 그것, 아니면 4B."""
    url = brief_url()
    if engine_ready(url):
        return engine_ask(url), {'name': 'large', 'model': engine_model(url), 'budget': LARGE_BUDGET}
    return local_ask(lock), dict(SMALL)
