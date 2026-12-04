"""검수 수정 기록 (v10.2 목표 5 · 형식 review_log/1).

검수 화면의 확인·제외·수정·추가·확인취소가 일어날 때마다 한 줄씩 덧붙이기만 한다(수정·삭제 없음).
재학습과 업무 지표 측정에 쓴다. 기록 실패는 검수 동작을 막지 않는다.

- origin: 'virtual'(가상 회의록) / 'real'. 프로젝트의 data_origin 값, 없으면 환경변수 B2_DATA_ORIGIN, 없으면 'real'.
  재학습 내보내기는 virtual만 쓴다. 기본값을 real로 둬서 표시가 없는 자료는 학습에 들어가지 않는다.
- holdout: 회의록 원본 파일 해시가 숨김 평가 목록(holdout_hashes.txt 또는 B2_HOLDOUT_HASHES 파일)에 있으면 true.
  내보내기에서 뺀다.
"""
import hashlib
import json
import os
import re
import time
from pathlib import Path

SCHEMA = 'review_log/1'
FIELDS = ('title', 'category', 'before', 'after', 'business_state', 'evidence')
_HOLDOUT = None


def holdout_hashes():
    global _HOLDOUT
    if _HOLDOUT is None:
        path = Path(os.environ.get('B2_HOLDOUT_HASHES') or Path(__file__).with_name('holdout_hashes.txt'))
        try:
            _HOLDOUT = {x.strip().lower() for x in path.read_text(encoding='utf-8').split() if re.fullmatch(r'[0-9a-fA-F]{64}', x.strip())}
        except OSError:
            _HOLDOUT = set()
    return _HOLDOUT


def _nums(text):
    return [x.replace(',', '') for x in re.findall(r'\d+(?:[.,]\d+)*', str(text or ''))]


def _flat(text):
    return re.sub(r'\s+', '', str(text or '')).casefold()


def _value_error(field, ai, human, lines, evidence):
    """이전 값·새 값 오류의 원인 분류: 단위 / 빠짐 / 비고 칸 / 다른 행 / 다른 값 / 지움."""
    label = '새 값' if field == 'after' else '이전 값'
    a, h = str(ai.get(field) or ''), str(human.get(field) or '')
    if not a.strip():
        kind = '빠짐'
    elif not h.strip():
        kind = '지움'
    elif _nums(a) and _nums(a) == _nums(h):
        kind = '단위'
    else:
        refs = {x['id']: str(x.get('text') or '') for x in lines or []}
        key = (_nums(h) or [_flat(h)])[-1]
        hit = lambda t: key in (_nums(t) if _nums(h) else [_flat(t)]) or (not _nums(h) and key in _flat(t))
        cited = [refs[i] for i in evidence or [] if i in refs]
        if any('비고' in t and hit(t.split('비고', 1)[1]) for t in cited):
            kind = '비고 칸'
        elif any(hit(t) for t in cited):
            kind = '다른 값'
        elif any(hit(t) for i, t in refs.items() if i not in (evidence or [])):
            kind = '다른 행'
        else:
            kind = '다른 값'
    return f'{label}-{kind}'


def classify(action, ai, human, lines):
    if action == '제외':
        return ['헛짚음']
    if action == '추가':
        return ['놓침']
    if action != '수정' or not ai or not human:
        return []
    out = []
    if _flat(ai.get('title')) != _flat(human.get('title')):
        out.append('항목명')
    for field in ('before', 'after'):
        if _flat(ai.get(field)) != _flat(human.get(field)):
            out.append(_value_error(field, ai, human, lines, ai.get('evidence')))
    if (ai.get('business_state') or '') != (human.get('business_state') or ''):
        out.append(f"상태-{ai.get('business_state') or '없음'}→{human.get('business_state') or '없음'}")
    if sorted(ai.get('evidence') or []) != sorted(human.get('evidence') or []):
        out.append('근거')
    return out


def _snapshot(item):
    return {k: item.get(k) for k in FIELDS} if item else None


def _first_ai(item):
    """사람이 손대기 전 AI 출력: 수정 이력의 첫 스냅숏, 없으면 지금 기록."""
    if not item or item.get('origin') == '직접 기록':
        return None
    history = item.get('edit_history') or []
    return _snapshot(history[0]['record'] if history else item)


def _prompt():
    try:
        from work.v3 import fast_ai
        return fast_ai.VERSION, hashlib.sha256(fast_ai.JOINT_PROMPT.encode()).hexdigest()[:16]
    except Exception:
        return None, None


def _origin(project):
    value = (project or {}).get('data_origin') or os.environ.get('B2_DATA_ORIGIN') or 'real'
    return value if value in ('virtual', 'real') else 'real'


def entry(w, action, item, meeting, actor, *, before=None, project=None, via='single'):
    """기록 한 줄(dict). before: 이번 동작 직전의 기록(수정일 때)."""
    lines = (meeting or {}).get('lines') or []
    evidence = set((before or item or {}).get('evidence') or []) | set((item or {}).get('evidence') or [])
    order = [x['id'] for x in lines]
    near = set()
    for ref in evidence:
        if ref in order:
            k = order.index(ref)
            near.update(order[max(0, k - 2):k + 3])
    ai = _first_ai(before or item)
    human = None if action == '제외' else _snapshot(item)
    metrics = (meeting or {}).get('metrics') or {}
    passes = metrics.get('passes') or [{}]
    fingerprint = (meeting or {}).get('fingerprint') or ''
    return {
        'id': w.uid(), 'schema': SCHEMA, 'at': w.now(), 'seq': time.time_ns(), 'action': action, 'via': via,
        'actor': (actor or {}).get('id'), 'project_id': (item or {}).get('project_id'),
        'meeting_id': (meeting or {}).get('id'), 'meeting_revision': (meeting or {}).get('revision'),
        'change_id': (item or {}).get('id'),
        'source': {'file_sha256': fingerprint,
                   'lines': [x for x in lines if x['id'] in near],
                   'all_lines_sha256': hashlib.sha256(json.dumps(lines, ensure_ascii=False).encode()).hexdigest()},
        'ai': {**ai, 'tier': ((before or item or {}).get('shadow_tier') or {}).get('tier'),
               'state_judge': (before or item or {}).get('state_judge'),
               'confidence': (before or item or {}).get('confidence')} if ai else None,
        'human': human,
        'changed_fields': [k for k in FIELDS if ai and human and _flat(ai.get(k)) != _flat(human.get(k))],
        'error_types': classify(action, ai, human, lines),
        'model': {'engine_model': os.environ.get('B2_ENGINE_MODEL') or metrics.get('model'),
                  'adapter': os.environ.get('B2_ADAPTER') or None,
                  'pipeline': passes[0].get('pipeline'), 'model_label': metrics.get('model'),
                  'extraction_version': _prompt()[0], 'prompt_sha256': _prompt()[1]},
        'origin': _origin(project),
        'holdout': fingerprint.lower() in holdout_hashes(),
        'review_seconds': None,
    }


def log(w, c, action, item, meeting=None, actor=None, *, before=None, project=None, via='single'):
    """같은 트랜잭션 안에서 한 줄 저장. 실패해도 예외를 밖으로 내지 않는다."""
    try:
        if meeting is None and item and item.get('meeting_id'):
            meeting = w.read(c, 'meeting', item['meeting_id'])
        if project is None and item and item.get('project_id'):
            project = w.read(c, 'project', item['project_id'])
        w.save(c, 'review_log', entry(w, action, item, meeting, actor, before=before, project=project, via=via))
    except Exception:
        pass


def summarize(entries):
    """회의록별 업무 지표: 확인·수정·제외·추가 수. 같은 항목에 여러 동작이 있으면 마지막 동작만 센다."""
    last = {}
    for e in sorted(entries, key=lambda e: (e['at'], e.get('seq', 0))):
        last[(e['meeting_id'], e.get('change_id') or e['id'])] = e
    per = {}
    for (mid, _), e in last.items():
        row = per.setdefault(mid, {'확인': 0, '수정': 0, '제외': 0, '추가': 0, '확인취소': 0})
        action = e['action']
        # 수정 뒤 확인한 항목은 '수정'으로 센다(사람이 고친 항목).
        if action == '확인' and any(x['action'] == '수정' and x.get('change_id') == e.get('change_id') for x in entries):
            action = '수정'
        row[action] = row.get(action, 0) + 1
    return per


def export_training(entries):
    """재학습용: 가상 회의록 기록만, 숨김 평가 제외, 사람 이름 대신 해시."""
    for e in entries:
        if e.get('origin') != 'virtual' or e.get('holdout'):
            continue
        yield {**e, 'actor': hashlib.sha256(str(e.get('actor')).encode()).hexdigest()[:12]}
