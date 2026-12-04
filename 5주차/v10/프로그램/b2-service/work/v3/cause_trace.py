"""원인 추적 대화 (2026-12-02, 6단계).

증상을 말하면 재료 마스터의 '원인 확인' 질문을 차례로 되물어 원인을 좁힌다. 모델을 쓰지 않는다.
- 데이터: work/v3/cause_data/<장비>.json (재료 마스터 → minutes-kit/build_cause_data.py)
- 시작: 질문에 증상(문제 이름·측정 용어)과 원인·대응을 묻는 말이 있을 때. '예전에 어떻게 해결했어'는 과거 사례(similar_cases)가 맡는다.
- 이어가기: 바로 앞 답이 확인 질문을 남겼으면 이번 메시지를 그 답으로 읽는다(예/아니오/모르겠어요/숫자).
  답이 아니게 보이면(새 질문) 추적을 끝내고 다른 답변 경로로 넘긴다.
- 결론: 가리키는 답이 나온 원인의 조치(원인·조치 시트), 다른 원인일 때 효과 없던 조치, 등록 회의록의 같은 사례.
"""
import json
import re
from pathlib import Path

from work.v3 import form_cases

DATA = Path(__file__).with_name('cause_data')
INTENT = re.compile(r'원인|왜\s|왜$|왜\?|이유|뭐가\s*문제|어떻게\s*(?:해야|하면|대응|조치|잡)|어떡|좁혀|진단|점검해\s*볼|확인해\s*볼|뭘\s*(?:봐야|확인)')
EXPERIENCE = re.compile(r'(?:예전|과거|이전)(?:에는?|엔|에)?\s*(?:어떻게|뭘로)\s*(?:했|해결|처리|대응)|비슷한\s*(?:사례|경험)|유사\s*사례')
YES = re.compile(r'^\s*(?:예|네|넵|넹|응|어|ㅇㅇ|맞아|맞습니다|맞아요|그래|그렇|있어|있습니다|있어요|있음|o|yes|y)\b|^\s*(?:예|네|응|맞|그렇|있)', re.I)
NO = re.compile(r'^\s*(?:아니|아뇨|아니요|노|없어|없습니다|없어요|없음|안\s|않|x|no|n)\b|^\s*(?:아니|아뇨|없|안\s*그)', re.I)
UNKNOWN = re.compile(r'모르|모름|확인\s*(?:안|못)|잘\s*모|글쎄|패스|건너')
_DATA = None


def problems():
    global _DATA
    if _DATA is None:
        _DATA = []
        for f in sorted(DATA.glob('*.json')):
            d = json.loads(f.read_text(encoding='utf-8'))
            for p in d['problems']:
                _DATA.append({**p, 'equipment': d['equipment']})
    return _DATA


def _words(text):
    return set(form_cases.terms(text))


def _shared(a, b):
    return {x for x in a if any(x == y or (min(len(x), len(y)) >= 2 and (x.startswith(y) or y.startswith(x))) for y in b)}


def detect(question):
    """질문과 가장 잘 맞는 문제들(동점이면 여럿)."""
    asked = _words(question)
    scored = []
    for p in problems():
        names = [p['name'], p['measure']] + p.get('aliases', [])
        best = max(len(_shared(asked, _words(n))) for n in names)
        need = len(_words(p['measure'])) if p['measure'] else 2
        if best >= min(2, need):
            scored.append((best, p))
    if not scored:
        return []
    top = max(s for s, _ in scored)
    return [p for s, p in scored if s == top]


def _hint(cause):
    return '숫자로 답해 주세요' if cause['answer'].startswith('수치') else '예 / 아니오 / 모르겠어요'


def _points(cause, reply):
    """True=이 원인 쪽, False=아님, None=모름/판단 불가."""
    rule = cause['points_if'].strip()
    if cause['answer'].startswith('수치'):
        m = re.search(r'[-+]?\d+(?:[.,]\d+)?', reply.replace(',', ''))
        if not m:
            return None
        value = float(m[0])
        op = re.match(r'\s*([<>]=?)\s*([-+]?\d+(?:\.\d+)?)', rule)
        if not op:
            return None
        limit = float(op[2])
        return {'>': value > limit, '>=': value >= limit, '<': value < limit, '<=': value <= limit}[op[1]]
    if UNKNOWN.search(reply):
        return None
    yes, no = bool(YES.search(reply)), bool(NO.search(reply))
    if yes == no:
        return None
    said = '예' if yes else '아니오'
    return said == rule


def _looks_like_answer(text, kind):
    t = text.strip()
    if len(t) > 40 or '?' in t and not UNKNOWN.search(t):
        return False
    if kind == 'problem':
        return True
    return bool(YES.search(t) or NO.search(t) or UNKNOWN.search(t) or re.search(r'\d', t))


def _result(message, state, *, options=None, sources=None, cases=None):
    return {'kind': 'conversation', 'mode': 'cause_trace', 'answerable': True, 'message': message,
            'points': [], 'sources': sources or [], 'trace': state, 'options': options or [], 'cases': cases or []}


def _ask(p, state, lead):
    queue = [c for c in p['causes'] if c['id'] not in state['ruled_out'] and c['id'] not in state['unknown']]
    if not queue:
        return None
    cause = queue[0]
    state.update(pending=cause['id'])
    options = [] if cause['answer'].startswith('수치') else ['예', '아니오', '모르겠어요']
    msg = f"{lead}\n\n확인 {len(state['asked']) + 1}: {cause['question']}\n({_hint(cause)})"
    state['asked'].append(cause['id'])
    return msg, options


def _conclude(w, c, actor, p, state, cause=None):
    lines = []
    if cause:
        state.update(pending=None, found=cause['id'])
        fix = [a for a in cause['actions'] if a['result'] == '해결']
        fail = [a for a in cause['actions'] if a['result'] != '해결']
        lines.append(f"'{cause['cause']}' 쪽일 가능성이 높아요.")
        for a in fix[:1]:
            extra = [f"일정 영향 약 {a['days']}일" if str(a['days']) not in ('', '0') else '', a['cost']]
            lines.append(f"권장 조치: {a['action']} ({a['reason']})" + (' · ' + ' · '.join(x for x in extra if x) if any(extra) else ''))
        for a in fail:
            lines.append(f"주의: '{a['action']}'은(는) 이 원인일 때 효과가 없었어요.")
        others = [x for x in p['causes'] if x['id'] != cause['id']]
        for o in others:
            tried = [a['action'] for a in o['actions'] if a['result'] == '해결']
            if tried and any(t in [a['action'] for a in fail] for t in tried):
                lines.append(f"(그 조치는 원인이 '{o['cause']}'일 때 해결된 방법이에요.)")
    else:
        state.update(pending=None, found=None)
        left = [x for x in p['causes'] if x['id'] in state['unknown']]
        if left:
            lines.append('답만으로는 원인을 하나로 좁히지 못했어요. 아래는 아직 확인하지 못한 가능성이에요.')
            lines += [f"- {x['cause']}: {x['question']}" for x in left]
        else:
            lines.append('등록된 원인 목록에는 해당하지 않는 것 같아요. 현장 담당자와 측정 조건부터 다시 확인해 주세요.')
    lines.append(f"\n근거: {p['equipment']} 재료 마스터(원인·조치, 가상 기준)")
    sources, cases = _past_cases(w, c, actor, p, cause)
    if cases:
        lines.append('등록 회의록에 같은 문제 사례가 있어요. 아래에서 원문을 확인할 수 있어요.')
    return '\n'.join(lines), sources, cases


def _past_cases(w, c, actor, p, cause):
    try:
        from work.v3.chat_tools import ReadTools
        from work.v3.similar_cases import _form_cases
        reader = ReadTools(w, c, actor)
        projects = {x['id']: x for x in reader.projects()}
        docs = {d['meeting_id']: d for d in reader.meetings()}
        wording = p['measure'] + ' ' + (cause['cause'] if cause else '')
        sources = []
        cases = _form_cases(docs, projects, wording, 1, sources, set())
        return sources, cases
    except Exception:
        return [], []


def respond(w, c, actor, question, immediate):
    """(context, result) 또는 None."""
    last = ((immediate or {}).get('job') or {}).get('result') or {}
    state = last.get('trace') if last.get('mode') == 'cause_trace' else None
    if state and state.get('pending'):
        kind = 'problem' if state['pending'] == 'problem' else 'cause'
        if not _looks_like_answer(question, kind):
            return None
        state = json.loads(json.dumps(state))
        if kind == 'problem':
            chosen = next((p for p in problems() if p['id'] in state['choices'] and _shared(_words(question), _words(p['name']))), None)
            if not chosen:
                return None
            return _start(w, c, actor, question, chosen)
        p = next(x for x in problems() if x['id'] == state['problem'])
        cause = next(x for x in p['causes'] if x['id'] == state['pending'])
        verdict = _points(cause, question)
        state['answers'][cause['id']] = question.strip()[:40]
        if verdict is True:
            message, sources, cases = _conclude(w, c, actor, p, state, cause)
            return _context(question), _result(message, state, sources=sources, cases=cases)
        (state['ruled_out'] if verdict is False else state['unknown']).append(cause['id'])
        lead = (f"그렇다면 '{cause['cause']}'은(는) 아닐 가능성이 커요." if verdict is False
                else f"'{cause['cause']}'은(는) 확인하지 못한 것으로 두고 다음으로 넘어갈게요.")
        asked = _ask(p, state, lead)
        if asked:
            return _context(question), _result(asked[0], state, options=asked[1])
        message, sources, cases = _conclude(w, c, actor, p, state)
        return _context(question), _result(message, state, sources=sources, cases=cases)
    if EXPERIENCE.search(question) or not INTENT.search(question):
        return None
    found = detect(question)
    if not found:
        return None
    if len(found) > 1:
        state = {'pending': 'problem', 'choices': [p['id'] for p in found], 'asked': [], 'answers': {}, 'ruled_out': [], 'unknown': []}
        names = [p['name'].replace(' 초과', '').replace(' 발생', '') for p in found]
        return _context(question), _result('어떤 증상인지 먼저 골라 주세요: ' + ' / '.join(names), state, options=names)
    return _start(w, c, actor, question, found[0])


def _start(w, c, actor, question, p):
    state = {'problem': p['id'], 'pending': None, 'asked': [], 'answers': {}, 'ruled_out': [], 'unknown': []}
    names = ', '.join(x['cause'] for x in p['causes'])
    if len(p['causes']) == 1:
        message, sources, cases = _conclude(w, c, actor, p, state, p['causes'][0])
        return _context(question), _result(f"{p['name']}의 등록된 원인은 하나예요.\n" + message, state, sources=sources, cases=cases)
    lead = (f"'{p['name']}' 원인을 좁혀 볼게요. {p['equipment']}에서 이 증상의 원인은 보통 {len(p['causes'])}가지예요: {names}.")
    asked = _ask(p, state, lead)
    return _context(question), _result(asked[0], state, options=asked[1])


def _context(question):
    return {'query': question, 'project_ids': [], 'label': '원인 추적 · 재료 마스터'}
