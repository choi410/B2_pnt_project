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


# ── v10.2 보완(12/5): 시드 묶음, origin 검사, 작은 Qwen3.5 구조 모델로 실제 학습 경로 ──

def _seed(tmp_path, count=12):
    import subprocess
    seed = tmp_path / 'seed.json'
    r = subprocess.run([sys.executable, str(HERE / 'seed' / 'make_seed.py'), '--out', str(seed), '--count', str(count)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = tmp_path / 'seed.jsonl'
    r = subprocess.run([sys.executable, str(HERE / 'seed' / 'seed_dataset.py'), '--seed', str(seed), '--service', str(SERVICE),
                        '--out', str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return seed, out


def test_seed_dataset_matches_service_input_and_cites_stated_numbers(tmp_path):
    from work.v3 import fast_ai
    from work.v17.changes import value_numbers
    seed, out = _seed(tmp_path)
    rows = [json.loads(l) for l in out.read_text(encoding='utf-8').splitlines()]
    truth = json.loads(seed.read_text(encoding='utf-8'))
    assert len(rows) == truth['meta']['documents']
    assert sum(r['meta']['items'] for r in rows) == truth['meta']['truth_items']
    for r in rows:
        assert r['meta']['origin'] == 'seed'
        assert r['messages'][0]['content'].startswith(fast_ai.JOINT_PROMPT)
        src = {x['id']: x['text'] for x in json.loads(r['messages'][1]['content'])['source_lines']}
        answer = json.loads(r['messages'][2]['content'])
        for c in answer['changes']:
            assert c[5] in ('요청', '확정', '보류', '철회') and c[6] and all(i in src for i in c[6])
            need, stated = value_numbers(c[3] + ' ' + c[4], ' '.join(src[i] for i in c[6]))
            assert not need - stated, c                     # 원문에 없는 숫자를 정답으로 가르치지 않는다


def test_train_rejects_unmarked_origin_and_dry_run_reports(tmp_path):
    import train_lora
    _, out = _seed(tmp_path, count=6)
    rep = train_lora.main(['--data', str(out), '--out', str(tmp_path / 'r'), '--dry-run'])
    assert rep['examples'] == 6 and rep['origins'] == {'seed': 6}
    bad = tmp_path / 'real.jsonl'
    row = json.loads(out.read_text(encoding='utf-8').splitlines()[0]); row['meta'].pop('origin')
    bad.write_text(json.dumps(row, ensure_ascii=False) + '\n', encoding='utf-8')
    with pytest.raises(SystemExit):
        train_lora.main(['--data', str(bad), '--out', str(tmp_path / 'r2'), '--dry-run'])


def test_train_lora_runs_on_tiny_qwen35_and_learns_answer_only(tmp_path):
    pytest.importorskip('torch'); pytest.importorskip('peft'); pytest.importorskip('tokenizers')
    tf = pytest.importorskip('transformers')
    if not hasattr(tf, 'Qwen3_5ForCausalLM'):
        pytest.skip('transformers 에 Qwen3.5 없음')
    from tokenizers import Tokenizer, models, trainers, pre_tokenizers, decoders
    from transformers import PreTrainedTokenizerFast, Qwen3_5ForCausalLM
    from transformers.models.qwen3_5 import Qwen3_5TextConfig
    import train_lora
    _, data = _seed(tmp_path, count=10)
    texts = [m['content'] for l in data.read_text(encoding='utf-8').splitlines() for m in json.loads(l)['messages']]
    tk = Tokenizer(models.BPE()); tk.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False); tk.decoder = decoders.ByteLevel()
    tk.train_from_iterator(texts, trainers.BpeTrainer(vocab_size=800, special_tokens=['<|im_start|>', '<|im_end|>', '<|endoftext|>'],
                                                       initial_alphabet=pre_tokenizers.ByteLevel.alphabet()))
    tok = PreTrainedTokenizerFast(tokenizer_object=tk, eos_token='<|im_end|>', pad_token='<|endoftext|>')
    tok.chat_template = ("{% for m in messages %}<|im_start|>{{ m['role'] }}\n{{ m['content'] }}<|im_end|>\n{% endfor %}"
                         "{% if add_generation_prompt %}<|im_start|>assistant\n{% if enable_thinking is defined and "
                         "enable_thinking is false %}<think>\n\n</think>\n\n{% endif %}{% endif %}")
    base = tmp_path / 'tiny'; tok.save_pretrained(base)
    cfg = Qwen3_5TextConfig(vocab_size=len(tok), hidden_size=32, intermediate_size=64, num_hidden_layers=4, num_attention_heads=2,
                            num_key_value_heads=1, head_dim=16, linear_num_key_heads=2, linear_num_value_heads=2,
                            linear_key_head_dim=8, linear_value_head_dim=8, max_position_embeddings=8192)
    Qwen3_5ForCausalLM(cfg).save_pretrained(base)
    row = json.loads(data.read_text(encoding='utf-8').splitlines()[0])
    assert train_lora.chat_prompt(tok, row['messages'][:2]).endswith('<think>\n\n</think>\n\n')   # 생각 모드 끔(서비스와 같음)
    x = train_lora.encode(tok, row, 100000)
    n_answer = len(tok(row['messages'][2]['content'] + tok.eos_token, add_special_tokens=False)['input_ids'])
    assert sum(1 for v in x['labels'] if v != -100) == n_answer                                   # 정답 부분만 손실
    rep = train_lora.main(['--data', str(data), '--base', str(base), '--out', str(tmp_path / 'run'), '--device', 'cpu',
                           '--dtype', 'float32', '--accum', '2', '--max-steps', '3', '--val-frac', '0.2'])
    assert rep['steps'] == 3 and (tmp_path / 'run' / 'adapter' / 'adapter_config.json').is_file()
    assert set(rep['lora_modules']) == {'q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj'}
    assert rep['val_loss_before'] is not None and rep['val_loss_after'] is not None
