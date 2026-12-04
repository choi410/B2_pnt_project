"""재학습 어댑터(LoRA) 버전 관리. 한 줄로 바꾸고 한 줄로 되돌린다.

  python adapters.py list
  python adapters.py add <어댑터.gguf> --id r1 --data <데이터 보고.json> --gate <gate 결과.json>
  python adapters.py use r1        # 다음 시작부터 r1 사용 (gate 통과한 것만)
  python adapters.py use base      # 되돌리기: 어댑터 없이 원래 모델

기록 파일: 이 폴더의 adapters.json (B2_ADAPTERS_FILE 로 바꿀 수 있음).
서비스는 시작할 때 active() 를 읽어 llama-server 에 --lora 로 붙인다(llama_chat.start_engine).
어댑터 파일 자체는 지우지 않는다. 바꾼 기록은 history 에 남는다.
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

FILE = Path(os.environ.get('B2_ADAPTERS_FILE') or Path(__file__).with_name('adapters.json'))


def _read():
    if FILE.is_file():
        return json.loads(FILE.read_text(encoding='utf-8'))
    return {'active': None, 'versions': [], 'history': []}


def _write(data):
    FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')


def active():
    """(id, gguf 경로) 또는 (None, None). 파일이 없거나 해시가 다르면 어댑터 없이 간다."""
    data = _read()
    vid = data.get('active')
    v = next((x for x in data['versions'] if x['id'] == vid), None)
    if not v:
        return None, None
    path = Path(v['path'])
    if not path.is_absolute():
        path = FILE.parent / path
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != v['sha256']:
        print(f'어댑터 {vid} 파일이 없거나 바뀌어 원래 모델로 시작합니다: {path}', file=sys.stderr)
        return None, None
    return vid, path


def add(path, vid, data_report=None, gate=None):
    data = _read()
    if any(x['id'] == vid for x in data['versions']):
        raise SystemExit(f'이미 있는 버전입니다: {vid}')
    path = Path(path).resolve()
    data['versions'].append({'id': vid, 'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                             'added_at': datetime.now().isoformat(timespec='seconds'),
                             'data': json.loads(Path(data_report).read_text(encoding='utf-8')) if data_report else None,
                             'gate': json.loads(Path(gate).read_text(encoding='utf-8')) if gate else None})
    _write(data)


def use(vid, force=False):
    data = _read()
    if vid == 'base':
        new = None
    else:
        v = next((x for x in data['versions'] if x['id'] == vid), None)
        if not v:
            raise SystemExit(f'없는 버전입니다: {vid}')
        if not force and not (v.get('gate') or {}).get('passed'):
            raise SystemExit(f'{vid} 는 자동 비교를 통과하지 못했습니다(합의 오탐 0, 재현율·정밀도 비악화). --force 없이는 쓰지 않습니다.')
        new = vid
    data['history'].append({'at': datetime.now().isoformat(timespec='seconds'), 'from': data.get('active'), 'to': new})
    data['active'] = new
    _write(data)
    print(f"사용 중: {new or 'base(어댑터 없음)'} · 서비스를 다시 시작하면 적용됩니다.")


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('list')
    a = sub.add_parser('add'); a.add_argument('path'); a.add_argument('--id', required=True)
    a.add_argument('--data'); a.add_argument('--gate')
    u = sub.add_parser('use'); u.add_argument('id'); u.add_argument('--force', action='store_true')
    args = ap.parse_args(argv)
    if args.cmd == 'list':
        data = _read()
        for v in data['versions']:
            mark = '*' if v['id'] == data.get('active') else ' '
            print(mark, v['id'], v['added_at'], 'gate', (v.get('gate') or {}).get('passed'), v['path'])
        print('사용 중:', data.get('active') or 'base')
    elif args.cmd == 'add':
        add(args.path, args.id, args.data, args.gate)
    else:
        use(args.id, args.force)


if __name__ == '__main__':
    main()
