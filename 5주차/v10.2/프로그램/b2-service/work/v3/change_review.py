"""변경 검토 답변 (v8.2에서 옮김, 2026-12-02): "롤 직경 600 mm로 변경하면 어때?", "압연 속도 올려도 될까?"

판단을 대신하지 않는다. 그 항목에 대해 회의록에 적힌 것을 네 묶음으로 모아 보여 준다. 모델을 부르지 않는다.
  1. 이 프로젝트의 기록        — 그 항목이 나온 회의록 문장(최신순)
  2. 이 프로젝트의 변경 이력    — 변경 기록 가운데 그 항목
  3. 다른 프로젝트의 같은 항목  — 같은 항목을 다룬 다른 프로젝트의 문장
  4. 이 항목을 바꾼 과거 조치    — 회의록 양식 사례(form_cases)에서 그 항목을 조치로 쓴 것과 결과(해결/효과 없음)
v8.2는 issue_cases·onboarding 모듈을 썼다. v9에는 없어서 같은 일을 form_cases와 이 파일 안의 작은 함수로 한다.
"""
import re

from work.v3 import form_cases

WANTS = re.compile(r'(?:조정|조절|하향|상향|바꾸|바꿔|변경|올리|올려|낮추|낮춰|늘리|늘려|줄이|줄여|교체|추가|적용|키우|키워|높이|높여)[가-힣]{0,3}?(?:면|도)\s*'
                   r'(?:어때|어떨|어떻|될까|돼|되나|되는지|괜찮|문제\s*없)'
                   r'|(?:로|으로)\s*(?:하면|가면|가도|해도)\s*(?:어때|어떨|될까|돼|괜찮)')
_NUMBER = re.compile(r'[±+\-]?\d[\d,.]*\s*(?:mm|㎜|cm|m/min|cycles/min|ton/cm|mg/cm²|㎛|μm|um|℃|°C|도|%|kPa|rpm|N/m|N|m|개|건|일|차|호기)?(?:로|으로)?')
_STOP = ('조정', '조절', '하향', '상향', '변경', '바꾸', '바꿔', '올리', '올려', '낮추', '낮춰', '늘리', '늘려', '줄이', '줄여', '교체하', '추가하', '적용하', '키우', '키워', '높이', '높여',
         '하면', '해도', '가면', '어때', '어떨', '어떻', '될까', '되나', '되는', '괜찮', '문제', '없', '있', '이번', '지금', '현재', '혹시', '그럼', '그러면',
         '프로젝트', '가상', '우리', '여기', '거기', '에서', '으로', '정도', '이상', '이하', '검토', '알려', '말해', '생각', '의견')
_JOSA = re.compile(r'(?:에서는|에서|으로|에는|은|는|이|가|을|를|의|도)$')
_META = re.compile(r'^\s*(?:프로젝트|회의명|회의일|회의장소|참석\s|작성\s|\*\s*(?:회의 구분|개조 내용|적용 장비))')
_HEADER = re.compile(r'^\s*(?:\d+\.|[-*])\s')
_SPEAKER = re.compile(r'^\s*\[[^\]]+\]\s*')
_TAIL = re.compile(r'\s*\((?:담당|일정|비고) [^()]*\)\s*$')
_flat = lambda text: re.sub(r'\s+', '', str(text or '')).casefold()
LIMIT = 4


def wants(question):
    return bool(WANTS.search(question))


def terms(question, project_names=()):
    """질문에서 항목을 가리키는 낱말: '롤직경 600mm로 변경하면 어때?' -> ['롤직경']."""
    text = str(question or '')
    name_words = {w for name in project_names for w in re.findall(r'[A-Za-z가-힣]{2,}', re.sub(r'\[[^\]]*\]', ' ', name))}
    for name in project_names:
        # 'CT-2701 [가상] 새온셀 양극 코터' → 전체, 코드('CT-2701'), 설명('새온셀 양극 코터') 모두 항목 낱말에서 뺀다
        for variant in (name, name.split(' [')[0], re.sub(r'^.*\]\s*', '', name)):
            if len(variant.strip()) >= 2:
                text = text.replace(variant, ' ')
    text = re.sub(r'\[[^\]]*\]', ' ', _NUMBER.sub(' ', text))
    # 한 글자 낱말이 이어지면 붙인다: '립 갭' → '립갭' (문장 비교는 띄어쓰기를 무시한다)
    text = re.sub(r'(?<![가-힣])([가-힣])\s+(?=[가-힣](?![가-힣]))', r'\1', text)
    text = re.sub(r'([가-힣]{2,})\s+([가-힣])(?![가-힣])', r'\1\2', text)   # '코팅 폭' → '코팅폭'
    out = []
    for token in re.findall(r'[A-Za-z가-힣]+', text):
        if len(token) >= 3:
            token = _JOSA.sub('', token) or token
        if token in name_words:
            continue   # 프로젝트 이름의 낱말('하람전지')은 항목이 아니다
        if len(token) >= 2 and not token.startswith(_STOP) and token not in out:
            out.append(token)
    return out[:4]


def proposed(question):
    found = re.search(r'(\d[\d,.]*\s*(?:mm|㎜|cm|m/min|cycles/min|ton/cm|mg/cm²|㎛|μm|℃|°C|도|%|kPa|rpm|N/m|N))\s*(?:로|으로)', question)
    return found.group(1) if found else ''


def clean(text):
    text = _SPEAKER.sub('', _TAIL.sub('', str(text or '')))
    return re.sub(r'^\s*(원인|대책|참고)\s*[:：]\s*', '', text).strip().rstrip('.')


def content_lines(m):
    out = []
    for line in m.get('lines') or []:
        text = str(line.get('text') or '').strip()
        if not text or _META.search(text):
            continue
        if _HEADER.match(text) and not re.search(r'\d{2,}|요청|필요|확인|회신|보류|조치', text):
            continue
        out.append({'id': line['id'], 'text': text})
    return out


def _josa(word, with_final, without):
    last = next((ch for ch in reversed(str(word)) if '가' <= ch <= '힣'), '')
    return with_final if not last or (ord(last) - 0xAC00) % 28 else without


def find(meetings, words):
    keys = [_flat(w) for w in words]
    exact, related = [], []
    for m in sorted(meetings, key=lambda m: (m.get('date') or '', m.get('created_at') or ''), reverse=True):
        for line in content_lines(m):
            flat = _flat(line['text'])
            hit = sum(k in flat for k in keys)
            if hit == len(keys):
                exact.append((m, line['id'], line['text']))
            elif hit and len(keys) > 1 and keys[-1] in flat:
                related.append((m, line['id'], line['text']))
    return exact, related


def past_actions(cases, words, projects):
    """사례에서 그 항목을 조치로 쓴 것: [(조치, 결과, 사례 이름)].
    사례의 마지막 조치는 사례가 해결됐으면 '해결'. 앞선 조치는 그 뒤에 재발이 있고 다른 조치로 바뀌었으면 '효과 없음'.
    조치 문장의 괄호(이유)는 항목 비교에서 뺀다: '심 교체 (립 갭 조정으로 해결되지 않음)'은 립 갭 조치가 아니다."""
    keys = [_flat(w) for w in words]
    out = []
    for case in cases:
        steps = case['steps']
        acts = [i for i, st in enumerate(steps) if st['role'] == '조치']
        for n, i in enumerate(acts):
            body = re.sub(r'\([^()]*\)', '', clean(steps[i]['text']))
            if not all(k in _flat(body) for k in keys):
                continue
            if n == len(acts) - 1:
                result = '해결' if case['resolved'] else '결과 기록 없음'
            else:
                between = [st['role'] for st in steps[i + 1:acts[n + 1]]]
                result = '효과 없음' if '재발' in between else '결과 기록 없음'
            name = projects.get(case['project_id'], {}).get('name', '').split(' [')[0]
            out.append((clean(steps[i]['text']), result, f"{name}: {case['subject']}"))
    return out


def answer(w, c, actor, question, project, projects):
    """(context, result) 또는 None(질문에서 항목을 찾지 못해 다른 경로로 넘김)."""
    from work.v3.topic_search import source_for
    from work.v17.retrieval import document_lines, registered_document
    words = terms(question, [p['name'] for p in projects])
    if not words:
        return None
    item = ' '.join(words)
    by_project = {p['id']: p for p in projects}
    meetings = [m for m in w.all_records(c, 'meeting') if m.get('project_id') in by_project and not m.get('deleted_at') and m.get('lines')]
    mine = [m for m in meetings if m['project_id'] == project['id']]
    others = [m for m in meetings if m['project_id'] != project['id']]
    own_exact, own_related = find(mine, words)
    other_exact, other_related = find(others, words)
    events = [e for e in w.all_records(c, 'change_event') if e.get('project_id') == project['id'] and not e.get('deleted_at')
              and not e.get('superseded_by_revision') and e.get('review_state') != '제외'
              and all(k in _flat(e.get('title')) for k in map(_flat, words))]
    value = proposed(question)
    actions = past_actions(form_cases.build(meetings), words, by_project)
    docs, sources, points = {}, [], []

    def cite(rows):
        sids = []
        for m, line_id, _ in rows[:3]:
            if m['id'] not in docs:
                doc = registered_document(m)
                docs[m['id']] = (doc, {l['id']: l for l in document_lines(doc)} if doc else {})
            doc, refs = docs[m['id']]
            if not doc or line_id not in refs:
                continue
            sid = f'S{len(sources) + 1}'
            source = source_for(doc, by_project[m['project_id']], sid, [refs[line_id]])
            source['exact_highlights'] = source['line_ids']
            sources.append(source)
            sids.append(sid)
        return sids

    short = lambda p: p['name'].split(' [')[0]
    row = lambda m, text, named=False: f"• {(short(by_project[m['project_id']]) + ' · ') if named else ''}{(m.get('date') or '')[:10]} {clean(text)}"
    more = lambda rows: f'  외 {len(rows) - LIMIT}건' if len(rows) > LIMIT else ''

    def add(title, rows, named=False, pid=None):
        body = [row(m, text, named) for m, _, text in rows[:LIMIT]] + ([more(rows)] if more(rows) else [])
        point = {'text': '■ ' + title + '\n' + '\n'.join(body), 'sources': cite(rows), 'verification': 'source_quote'}
        if pid:
            point.update(project_id=pid, project_name=by_project[pid]['name'])
        points.append(point)

    if own_exact:
        add(f"이 프로젝트의 기록 — '{item}'", own_exact, pid=project['id'])
    elif own_related:
        add(f"이 프로젝트의 관련 기록 — '{item}'{_josa(item, '과', '와')} 꼭 맞는 문장은 없고 '{words[-1]}'{_josa(words[-1], '이', '가')} 나온 문장",
            own_related, pid=project['id'])
    if events:
        rows = [f"• {e.get('title')}: " + (f"{e.get('before')} → " if e.get('before') else '') + f"{e.get('after')} ({e.get('business_state')})"
                for e in events[:LIMIT]]
        points.append({'text': '■ 이 프로젝트의 변경 이력\n' + '\n'.join(rows), 'sources': [], 'project_id': project['id'],
                       'project_name': project['name'], 'verification': 'source_quote'})
    shown_others = other_exact or ([] if own_exact else other_related)
    if shown_others:
        if value:
            shown_others = sorted(shown_others, key=lambda r: _flat(value) not in _flat(r[2]))
        add("다른 프로젝트의 같은 항목" if other_exact else f"다른 프로젝트의 관련 기록 — '{words[-1]}'{_josa(words[-1], '이', '가')} 나온 문장",
            shown_others, named=True)
    if actions:
        tally = {}
        for name, result, where in actions:
            tally.setdefault((name, result), []).append(where)
        rows = [f"• {name} — {result} {len(where)}건 ({' / '.join(where[:2])}{' 외' if len(where) > 2 else ''})"
                for (name, result), where in list(tally.items())[:LIMIT]]
        points.append({'text': '■ 이 항목을 바꾼 과거 조치 (회의록 문제 사례 기준)\n' + '\n'.join(rows), 'sources': [], 'verification': 'source_quote'})
    if not points:
        message = (f"{project['name']} · '{item}' 변경 검토 — 이 프로젝트와 다른 프로젝트의 회의록 어디에도 '{item}' 기록이 없어요. "
                   '기록으로는 판단할 근거가 없습니다. 항목 이름을 회의록에 적힌 말로 바꿔 물어보시면 다시 찾아볼게요.')
    else:
        parts = [f"이 프로젝트 기록 {len(own_exact)}건" if own_exact else "이 프로젝트 회의록에는 꼭 맞는 기록이 없고" if not events else '']
        if events:
            parts.append(f'변경 이력 {len(events)}건')
        if other_exact:
            parts.append(f'다른 프로젝트 기록 {len(other_exact)}건')
        if actions:
            parts.append(f'과거 조치 {len(actions)}건')
        message = f"{project['name']} · '{item}' 변경 검토" + (f' ({value})' if value else '') + ' — ' + ', '.join(p for p in parts if p) + '을 찾았어요.'
        points.append({'text': '■ 참고\n• 회의록에 적힌 내용만 모았습니다. 변경해도 되는지는 기록만으로 판단하지 않아요'
                               + (f'. 바꾸려는 값 {value}이 기록에 직접 나온 경우에만 위에 보입니다.' if value else '.'),
                       'sources': [], 'verification': 'source_quote'})
    context = {'query': question, 'project_ids': [project['id']], 'project_id': project['id'], 'label': project['name'] + ' · 변경 검토',
               'subject': item, 'time_scope': {}, 'meeting_ids': []}
    return context, {'kind': 'documents', 'mode': 'change_review', 'answerable': bool(points), 'points': points, 'sources': sources,
                     'message': message, 'notice': f"회의록 기준 · 항목 낱말 {words} · 프로젝트 {len(projects)}개의 회의록 {len(meetings)}건에서 찾음 · AI 판단 없음",
                     'searched_projects': len(projects), 'searched_meetings': len(meetings)}
