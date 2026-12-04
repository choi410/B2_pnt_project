"""v10.2 회의록 등록 경로 평가기 (llama.cpp 엔진).

결과/ch/결과/_실행/어려운묶음/evaluate.py 와 같은 방식(격리 DB, 화면과 같은 /api/v3/imports → /register 경로)으로
회의록을 한 건씩 등록하고 분석이 끝날 때까지 기다려 변경 기록을 raw.jsonl 에 남긴다.
운영 엔진(8793)과 운영 데이터는 건드리지 않는다: 평가용 llama-server 를 다른 포트에 따로 띄우거나(--port),
이미 떠 있는 평가용 엔진 주소(--engine-url)를 받는다.

예)
  python -B -X utf8 eval_v102.py --program ..\\v10.2\\프로그램 --set hard --inputs 자료\\hard --out 결과\\baseline_hard \\
      --engine-exe <llama-server.exe 폴더> --model-path <Qwen3.5-9B-Q8_0.gguf> --model-base <models\\base> --port 8795
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
from pathlib import Path


def wait_engine(url, seconds=300):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(url + '/v1/models', timeout=3) as res:
                return json.load(res)['data'][0]['id']
        except Exception:
            time.sleep(1)
    raise RuntimeError(f'평가용 엔진이 {url} 에서 응답하지 않습니다.')


def start_engine(a, program, log_path):
    sys.path.insert(0, str(program / 'b2-service'))
    from work.v3.llama_chat import ENGINE_CONTEXT, ENGINE_SLOTS
    exe = Path(a.engine_exe) / 'llama-server.exe'
    if not exe.is_file():
        exe = Path(a.engine_exe) / 'llama-server'
    cmd = [str(exe), '-m', str(a.model_path), '-ngl', str(a.ngl), '-c', str(a.ctx or ENGINE_CONTEXT), '-np', str(a.slots or ENGINE_SLOTS),
           '--cache-ram', '0', '-fa', 'on', '--reasoning', 'off', '--host', '127.0.0.1', '--port', str(a.port), '--no-webui',
           *(['--lora', str(a.lora)] if a.lora else [])]
    stream = open(log_path, 'w', encoding='utf-8')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    proc = subprocess.Popen(cmd, cwd=exe.parent, stdout=stream, stderr=stream, creationflags=flags)
    return proc, f'http://127.0.0.1:{a.port}', {'engine_command': cmd}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--program', type=Path, required=True, help='v10.2\\프로그램')
    p.add_argument('--set', required=True, help='easy / hard / new (이름표)')
    p.add_argument('--inputs', type=Path, required=True)
    p.add_argument('--manifest', type=Path, help='기본: inputs\\input_manifest.json')
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--engine-url')
    p.add_argument('--engine-exe')
    p.add_argument('--model-path', type=Path)
    p.add_argument('--lora', type=Path, help='재학습 어댑터(GGUF). 붙이면 분석 캐시 키와 기록에 어댑터 이름이 들어간다')
    p.add_argument('--ngl', type=int, default=99)
    p.add_argument('--ctx', type=int)
    p.add_argument('--slots', type=int)
    p.add_argument('--model-base', type=Path, required=True, help='토크나이저(models\\base)')
    p.add_argument('--embedding-dir', type=Path)
    p.add_argument('--port', type=int, default=8795)
    p.add_argument('--ids', nargs='+')
    p.add_argument('--seconds', type=float, default=600)
    p.add_argument('--label', default='v10.2-baseline')
    a = p.parse_args()
    if a.port == 8793 and not a.engine_url:
        p.error('8793은 운영 엔진 포트입니다. 다른 포트를 쓰세요.')
    program = a.program.resolve()
    a.out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((a.manifest or a.inputs / 'input_manifest.json').read_text(encoding='utf-8'))
    if a.ids:
        manifest = [c for c in manifest if c['id'] in a.ids]
    for case in manifest:
        assert hashlib.sha256((a.inputs / case['file']).read_bytes()).hexdigest() == case['sha256'], case['id']

    engine_proc = None
    config = {'label': a.label, 'set': a.set, 'program': str(program)}
    if a.engine_url:
        url = a.engine_url.rstrip('/')
    else:
        engine_proc, url, info = start_engine(a, program, a.out / 'engine.log')
        config.update(info)
    model_id = wait_engine(url)
    config.update(engine_url=url, engine_model=model_id)

    for key in list(os.environ):
        if key.upper().startswith(('B2_', 'SMTP_')):
            del os.environ[key]
    raw = a.out / 'raw.jsonl'
    seen = {json.loads(l)['id'] for l in raw.read_text(encoding='utf-8').splitlines() if l.strip()} if raw.exists() else set()
    data = Path(tempfile.mkdtemp(prefix=f'run-{len(seen)}-', dir=a.out))
    os.environ.update(
        PYTHONUTF8='1', B2_DEMO_MODE='1', B2_TEAM_TESTING='1', B2_INCLUDE_SAMPLE='0', B2_STAGE_LOCAL='1',
        B2_TEAM_DATA_DIR=str(data), B2_DATABASE=str(data / 'workspace.sqlite3'),
        B2_MODEL_RESULTS=str(data / 'models'), B2_ANALYSIS_CACHE_DIR=str(data / 'cache'),
        B2_LLAMA_DISABLE='1', B2_ENGINE_URL=url, B2_CHAT_ENGINE_URL=url, B2_ENGINE_MODE='chat',
        B2_ENGINE_MODEL=Path(model_id).name + (f'+{a.lora.stem}' if a.lora else ''), B2_WARMUP='0', B2_MODEL_BASE=str(a.model_base.resolve()),
        MAIL_MODE='console', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    if a.lora:
        os.environ['B2_ADAPTER'] = a.lora.stem
    if a.embedding_dir:
        os.environ['B2_EMBEDDING_MODEL_DIR'] = str(a.embedding_dir.resolve())
    sys.path[:0] = [str(program / 'b2-service'), str(program / 'b2-model')]
    from fastapi.testclient import TestClient
    from work.v3.server import app, legacy as w
    assert Path(w.DB).resolve().is_relative_to(data.resolve())
    (a.out / 'configuration.json').write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
    print('READY', a.set, model_id, flush=True)
    try:
        with TestClient(app, headers={'X-B2-Request': 'workspace'}) as client:
            version = client.get('/api/package-info').json()['version']
            client.post('/api/demo-login', json={'username': 'team1'}).raise_for_status()
            projects = {}
            for case in manifest:
                name = case['project']
                if name not in projects:
                    r = client.post('/api/projects', json={'name': name, 'members': ['team1']})
                    r.raise_for_status()
                    projects[name] = r.json()['id']
                if case['id'] in seen:
                    continue
                path = a.inputs / case['file']
                row = {'id': case['id'], 'set': a.set, 'version': version, 'engine_model': model_id,
                       'input_sha256': case['sha256'], 'changes': [], 'source': []}
                begin = time.perf_counter()
                print('START', case['id'], flush=True)
                try:
                    r = client.post('/api/v3/imports', files={'files': (path.name, path.read_bytes(),
                                    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})
                    r.raise_for_status()
                    payload = r.json()
                    assert not payload['errors'], payload['errors']
                    staging = payload['items'][0]
                    r = client.post('/api/v3/register', json={'items': [{'id': staging['id'], 'project_id': projects[name],
                                    'title': case['title'], 'date': case['date'], 'confirmed': True}]})
                    r.raise_for_status()
                    payload = r.json()
                    assert not payload['errors'], payload['errors']
                    reg = payload['registered'][0]
                    row['duplicate'] = bool(reg.get('duplicate'))
                    meeting = reg['id']
                    if row['duplicate']:
                        row.update(state='ready', note='중복으로 등록 거부(새 분석 없음)')
                    else:
                        while True:
                            with w.connect() as db:
                                record = w.read(db, 'meeting', meeting)
                                row['source'] = record['lines']
                                if record['analysis_state'] in ('ready', 'failed'):
                                    row['changes'] = [e for e in w.all_records(db, 'change_event')
                                                      if e['meeting_id'] == meeting and not e.get('superseded_by_revision')]
                                    row['checks'] = record.get('checks')
                                    row.update(state=record['analysis_state'], error=record.get('error', ''),
                                               metrics=record.get('metrics'))
                                    break
                            if time.perf_counter() - begin >= a.seconds:
                                raise TimeoutError(f'{a.seconds:g}초 초과')
                            time.sleep(.25)
                except Exception as exc:
                    traceback.print_exc()
                    row.update(state='failed', error=f'{type(exc).__name__}: {exc}')
                row['elapsed_seconds'] = round(time.perf_counter() - begin, 3)
                with raw.open('a', encoding='utf-8') as fh:
                    fh.write(json.dumps(row, ensure_ascii=False) + '\n')
                print('DONE', case['id'], row['state'], len(row['changes']), row['elapsed_seconds'], row.get('error', ''), flush=True)
    finally:
        if engine_proc:
            engine_proc.terminate()


if __name__ == '__main__':
    main()
