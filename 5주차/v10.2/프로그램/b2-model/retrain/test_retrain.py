"""재학습 순환 도구 검사(모델 없이): 데이터 만들기 거르기, 자동 비교, 버전 교체·되돌리기."""
import importlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SERVICE = HERE.parent.parent / 'b2-service'
sys.path[:0] = [str(HERE), str(SERVICE)]


def metrics(recall=0.9, precision=0.9, wrong=0, failed=0, sec=5.0):
    one = {'recall': recall, 'precision': precision, 'wrong_agreements': wrong, 'failed_documents': failed,
           'seconds_per_document_mean': sec}
    return {'easy': dict(one), 'hard': dict(one)}


def test_gate_requires_zero_wrong_agreements_and_no_drop():
    from gate import judge
    assert judge(metrics(), metrics(recall=0.92))['passed']
    assert not judge(metrics(), metrics(recall=0.92, wrong=1))['passed']
    assert not judge(metrics(), metrics(precision=0.89))['passed']
    assert judge(metrics(), metrics(precision=0.89), tolerance=0.02)['passed']
    assert not judge(metrics(sec=5), metrics(sec=16))['passed']


def test_adapter_switch_and_one_line_rollback(tmp_path, monkeypatch):
    monkeypatch.setenv('B2_ADAPTERS_FILE', str(tmp_path / 'adapters.json'))
    import adapters
    importlib.reload(adapters)
    lora = tmp_path / 'r1.gguf'; lora.write_bytes(b'lora')
    passed = tmp_path / 'gate.json'; passed.write_text(json.dumps({'passed': True}))
    failed = tmp_path / 'gate2.json'; failed.write_text(json.dumps({'passed': False}))
    adapters.add(lora, 'r1', gate=passed)
    adapters.add(lora, 'r2', gate=failed)
    assert adapters.active() == (None, None)
    adapters.use('r1')
    assert adapters.active() == ('r1', lora.resolve())
    with pytest.raises(SystemExit):
        adapters.use('r2')                      # 자동 비교를 못 넘은 버전은 거부
    adapters.use('base')                        # 되돌리기
    assert adapters.active() == (None, None)
    adapters.use('r1'); lora.write_bytes(b'changed')
    assert adapters.active() == (None, None)    # 파일이 바뀌면 원래 모델로
    assert [h['to'] for h in json.loads((tmp_path / 'adapters.json').read_text())['history']] == ['r1', None, 'r1']


def _db(path, rows):
    c = sqlite3.connect(path)
    c.execute('CREATE TABLE records(kind TEXT, id TEXT, payload TEXT, PRIMARY KEY(kind,id))')
    for kind, row in rows:
        c.execute('INSERT INTO records VALUES(?,?,?)', (kind, row['id'], json.dumps(row, ensure_ascii=False)))
    c.commit(); c.close()


def test_dataset_takes_only_virtual_fully_reviewed_non_holdout_meetings(tmp_path):
    lines = [{'id': 'L001', 'text': '1. 권취 장력'}, {'id': 'L002', 'text': '[고객사] 권취 장력 20 N에서 22 N으로 올려 주세요.'}]
    meet = lambda mid, pid, fp: {'id': mid, 'project_id': pid, 'lines': lines, 'analysis_state': 'ready', 'date': '2026-11-01',
                                 'fingerprint': fp, 'v3_bundle': {'summary': [], 'decisions': [], 'candidates': []}}
    ev = lambda eid, mid, state, review: {'id': eid, 'project_id': 'PV', 'meeting_id': mid, 'title': '권취 장력', 'category': '사양',
                                          'before': '20 N', 'after': '22 N', 'business_state': state, 'evidence': ['L002'],
                                          'review_state': review}
    holdout = (SERVICE / 'work' / 'v3' / 'holdout_hashes.txt').read_text().split()[-1]
    _db(tmp_path / 'w.sqlite3', [
        ('project', {'id': 'PV', 'data_origin': 'virtual'}), ('project', {'id': 'PR'}),
        ('meeting', meet('M1', 'PV', 'a' * 64)), ('meeting', meet('M2', 'PV', 'b' * 64)),
        ('meeting', meet('M3', 'PR', 'c' * 64)), ('meeting', meet('M4', 'PV', holdout)),
        ('change_event', ev('E1', 'M1', '요청', '확인됨')), ('change_event', ev('E2', 'M1', '확정', '제외')),
        ('change_event', ev('E3', 'M2', '요청', '검토 전')),
        ('change_event', {**ev('E4', 'M3', '요청', '확인됨'), 'project_id': 'PR'}),
        ('change_event', ev('E5', 'M4', '요청', '확인됨')),
    ])
    import subprocess
    out = tmp_path / 'd.jsonl'
    r = subprocess.run([sys.executable, str(HERE / 'build_dataset.py'), '--db', str(tmp_path / 'w.sqlite3'),
                        '--service', str(SERVICE), '--out', str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    report = json.loads(r.stdout.strip().splitlines()[-1])
    assert report['examples'] == 1 and report['skipped'] == {'검수 안 끝남': 1, '실제 또는 표시 없음': 1, '숨김 평가': 1}
    row = json.loads(out.read_text().splitlines()[0])
    answer = json.loads(row['messages'][2]['content'])
    assert answer['changes'] == [[None, '권취 장력', '사양', '20 N', '22 N', '요청', ['L002']]]
    from work.v3 import fast_ai
    assert row['messages'][0]['content'].startswith(fast_ai.JOINT_PROMPT)
