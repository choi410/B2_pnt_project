"""회의록 양식에서 문제 → 원인 → 조치 → 결과 사례를 규칙으로 뽑는다 (2026-12-02, 5단계).

프로젝트 내용이 아니라 양식 규칙만 쓴다. 그래서 어느 프로젝트 회의록이든 같은 코드로 동작한다.
- 문장: [발언자] 내용 (담당 · 일정 · 비고). 비고 낱말: 미달·검토 중·조치 중·완료·확정 등.
- 시작점: '대책:' 문장. 같은 안건(번호 제목) 안에서 그 위의 가장 가까운 일반 문장이 문제, 사이의 '원인:'이 원인.
- 이어 붙이기: 뒤 회의에서 같은 대상(핵심 낱말 2개 이상 겹침)을 말한 문장을 차례로 붙인다.
  다시 미달이면 재발, '원인:'/'대책:'이면 새 원인·조치, '만 원'과 '부담'이면 비용, 충족·해결·완료면 결과.
- 문장 끝 괄호의 시험 조건(코팅 폭, 속도…)은 모든 측정 문장에 되풀이되므로 대상 비교에서 뺀다.
모델을 쓰지 않는다. 결과는 원문 문장(회의·줄 번호)만 담는다.
"""
import re

VERSION = 1
_SPEAKER = re.compile(r'^\s*\[([^\]]+)\]\s*')
_TAIL = re.compile(r'\s*\(((?:담당|일정|비고) [^()]*)\)\s*$')
_REMARK = re.compile(r'비고\s+([^·()]+?)\s*(?:\)|·|$)')
_PAREN = re.compile(r'\([^()]*\)')
_HEADING = re.compile(r'^\s*\d+\.\s')
CAUSE = re.compile(r'^\s*원인(?:\s*재검토)?\s*[:：]')
ACTION = re.compile(r'^\s*(?:대책|조치)\s*[:：]')
RESULT = re.compile(r'충족|해결|이상\s*없|합격|재입고\s*완료|입고\s*완료|반영\s*완료|시공\s*완료|교체\s*완료|0\s*회')
PROBLEM = re.compile(r'고장|지연|불량|부족|간섭|초과|미달|파단|협소|좁음|누락|불편')
COST = re.compile(r'만\s*원.*부담|부담.*만\s*원|만\s*원.*정산')
STOP = set('''측정 기준 초과 미달 충족 미충족 확인 완료 예정 진행 변경 추가 대책 원인 판단 조정 재측정 결과 이번 다음 회의
진행 중 협의 검토 반영 요청 확정 결정 관련 사항 부분 이상 없음 발생 경우 위치 일정 비용 부담 기술 자료 송부 착수 회신 통보
pnt 고객사 협력사 팀 후 전 및 등 는 은 이 가 을 를 로 으로 에서 에 의 와 과 해결 결과로 다시'''.split())


def statement(text):
    """(발언자, 본문, 비고) 또는 None."""
    text = str(text or '')
    m = _SPEAKER.match(text)
    if not m:
        return None
    tail = _TAIL.search(text)
    remark = ''
    if tail:
        r = _REMARK.search(tail[1])
        remark = r[1].strip() if r else ''
    body = _TAIL.sub('', text[m.end():]).strip()
    return m[1].strip(), body, remark


def terms(body):
    core = _PAREN.sub(' ', re.sub(r'^\s*(?:원인|대책|조치)(?:\s*재검토)?\s*[:：]', '', body))
    words = re.findall(r'[가-힣]{2,}|[A-Za-z]{2,}', core)
    out = []
    for w in words:
        m = re.search(r'(?:으로는|으로|에서|에는|를|을|은|는|의|와|과|에|로|이|가|도)$', w)
        if m and len(w) - len(m[0]) >= 2:
            w = w[:m.start()]
        if len(w) >= 2 and w.lower() not in STOP and w not in STOP:
            out.append(w.lower())
    return out


def _same_subject(a, b):
    a, b = set(a), set(b)
    shared = a & b
    return len(shared) >= 2 or (len(shared) == 1 and min(len(a), len(b)) <= 2 and len(next(iter(shared))) >= 3)


def build(meetings):
    """meetings: [{'id','project_id','date','title','lines':[{'id','text'}]}] → 사례 목록."""
    cases = []
    history = {}
    order = sorted(meetings, key=lambda m: (m.get('project_id') or '', m.get('date') or '', _nth(m)))
    for m in order:
        rows = []
        section = ''
        for line in m.get('lines') or []:
            text = str(line.get('text') or '')
            if _HEADING.match(text):
                section = text
                continue
            st = statement(text)
            if st:
                rows.append({'meeting_id': m['id'], 'project_id': m.get('project_id'), 'date': m.get('date') or '',
                             'line_id': line['id'], 'speaker': st[0], 'body': st[1], 'remark': st[2],
                             'section': section, 'terms': terms(st[1]), 'text': text})
        used = set()
        # 1) 앞선 사례에 이어지는 문장: 대상 낱말이 가장 많이 겹치는 사례 하나에만 붙인다.
        open_cases = [c for c in cases if c['project_id'] == m.get('project_id')]
        for i, r in enumerate(rows):
            follow = CAUSE.match(r['body']) or ACTION.match(r['body'])
            if follow:
                # 원인·대책 줄은 바로 위 문장이 붙은 사례에 이어 붙인다.
                prev = (m['id'], rows[i - 1]['line_id']) if i else None
                owner = next((c for c in open_cases if prev in c['_lines']), None)
                if owner:
                    _add(owner, _role(r, owner), r); used.add(r['line_id'])
                continue
            best, score = None, 0
            for c in open_cases:
                n = _overlap(c['key'], r['terms'])
                if n > score:
                    best, score = c, n
            if not best or score < 2:
                continue
            role = _role(r, best)
            if role == '진행' and (best['resolved'] or best['progress'] >= 3):
                continue
            if role == '결과' and best['resolved'] and best.get('resolved_in') != m['id']:
                continue   # 결과가 난 회의 안에서는 뒤 문장(측정값)까지 붙인다
            if role == '재발' and _overlap(best['problem_terms'], r['terms']) < 2:
                continue
            _add(best, role, r)
            used.add(r['line_id'])
        # 2) 새 사례: 이 회의의 '대책:' 문장
        for i, r in enumerate(rows):
            if r['line_id'] in used or not ACTION.match(r['body']):
                continue
            j = i - 1
            causes = []
            while j >= 0 and rows[j]['section'] == r['section'] and (CAUSE.match(rows[j]['body']) or ACTION.match(rows[j]['body'])):
                if CAUSE.match(rows[j]['body']):
                    causes.insert(0, rows[j])
                j -= 1
            if j < 0:
                continue
            if rows[j]['section'] != r['section']:
                if not re.search(r'대책|조치', r['section']):
                    continue
                # 대책만 모은 안건('2. 대책'): 바로 앞 안건에서 대책과 대상이 가장 많이 겹치는 문장이 문제다
                before = [x for x in rows[:j + 1] if x['section'] == rows[j]['section'] and not CAUSE.match(x['body'])]
                j = rows.index(max(before, key=lambda x: (_overlap(x['terms'], r['terms']), bool(PROBLEM.search(x['body'])))))
            seed = rows[j]
            if seed['line_id'] in used:
                continue   # 이미 앞선 사례의 재발로 붙은 문장: 그 사례에 원인·대책을 붙인다
            case = {'project_id': seed['project_id'], 'key': list(dict.fromkeys(seed['terms'] + r['terms'])),
                    'problem_terms': seed['terms'], 'subject': _subject(seed['body']), 'steps': [], 'resolved': False,
                    'progress': 0, '_lines': set()}
            earlier = [x for x in history.get(seed['project_id'], [])[-60:]
                       if PROBLEM.search(x['body']) and _overlap(x['terms'], seed['terms'] + r['terms']) >= 2
                       and not any((x['meeting_id'], x['line_id']) in c['_lines'] for c in cases)]
            if earlier:
                _add(case, '문제', earlier[-1])
            _add(case, '문제', seed)
            for cause in causes:
                _add(case, '원인', cause)
            _add(case, '조치', r)
            used.update(x['line_id'] for x in [seed, r] + causes)
            cases.append(case)
        history.setdefault(m.get('project_id'), []).extend(rows)
        # 3) 이 회의의 남은 비용 문장(만 원): 같은 회의에서 생긴 사례 중 대상이 가장 많이 겹치는 사례에 붙인다.
        fresh = [c for c in cases if c['project_id'] == m.get('project_id') and any(st['meeting_id'] == m['id'] for st in c['steps'])]
        for r in rows:
            if r['line_id'] in used or not re.search(r'만\s*원', r['body']):
                continue
            best = max(fresh, key=lambda c: _overlap(c['key'], r['terms']), default=None)
            if best and _overlap(best['key'], r['terms']) >= 1:
                _add(best, '비용', r); used.add(r['line_id'])
    for c in cases:
        for k in ('_lines', 'progress', 'problem_terms', 'resolved_in'):
            c.pop(k, None)
    return cases


def _nth(m):
    n = re.search(r'(\d+)\s*차', m.get('title') or '')
    return int(n[1]) if n else 10 ** 6


def _subject(body):
    s = _PAREN.sub('', body)
    s = re.split(r'\s*(?:[-+±]?\d|,|:)', s, 1)[0]
    return s.strip(' ,.')[:40] or body[:40]


def _role(r, c):
    body, remark = r['body'], r['remark']
    if CAUSE.match(body):
        return '원인'
    if ACTION.match(body):
        return '조치'
    if remark == '미달':
        return '재발'
    if COST.search(body):
        return '비용'
    if RESULT.search(body) and not re.search(r'조건부|대기|예정', body) and remark in ('완료', '합격', '확정', ''):
        return '결과'
    return '진행'


def _overlap(a, b):
    return len(set(a) & set(b))


def _add(case, role, row):
    case['steps'].append({k: row[k] for k in ('meeting_id', 'line_id', 'date', 'text')} | {'role': role})
    case['_lines'].add((row['meeting_id'], row['line_id']))
    if role in ('원인', '조치'):
        case['key'] = list(dict.fromkeys(case['key'] + row['terms']))
    if role == '진행':
        case['progress'] += 1
    if role == '결과':
        case['resolved'] = True
        case['resolved_in'] = row['meeting_id']
    if role == '재발':
        case['resolved'] = False


def match(cases, wording, limit=3):
    """질문과 대상 낱말이 겹치는 사례. 해결된 사례·많이 겹치는 사례 순."""
    asked = set(terms(wording))
    scored = []
    for c in cases:
        problem = ' '.join(st['text'] for st in c['steps'] if st['role'] in ('문제', '재발'))
        words = set(c['key']) | set(terms(problem))
        # 말투가 붙은 낱말('간섭나', '철골이랑')도 앞부분이 같으면 같은 낱말로 본다.
        shared = {a for a in asked if any(a == w or (min(len(a), len(w)) >= 2 and (a.startswith(w) or w.startswith(a))) for w in words)}
        score = len(shared) + (1 if any(len(w) >= 3 for w in shared) else 0)
        if len(shared) >= 2 or (shared and score >= 2):
            scored.append((score, c['resolved'], c))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    top = scored[0][0] if scored else 0
    # 가장 잘 맞는 사례와 점수 차가 1 이하인 것만 함께 보여 준다(우연히 낱말 하나 겹친 사례는 뺀다).
    return [c for score, _, c in scored[:limit] if score >= top - 1]
