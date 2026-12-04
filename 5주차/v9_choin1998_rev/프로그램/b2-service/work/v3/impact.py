"""영향 분석: 회의록 기록(변경이력·진행 단계)을 마스터플랜·원인조치표·비용기준에 연결해 결론 카드를 만든다.

원칙
- 숫자(일정·비용·지체상금)는 이 모듈의 코드가 계산한다. AI는 계산 결과 안에서 원인과 조치 순서를 판단하고 설명만 쓴다.
- AI 답에 계산 결과에 없는 행 ID·숫자가 있으면 버리고 규칙 판단을 쓴다.
- 기준 데이터(표준공정표, 재료마스터 원인조치·비용기준)는 impact_data/ 의 가상 자료다. 화면에 '가상'으로 표시한다.
"""
from datetime import date, timedelta
from pathlib import Path
import json, re

DATA = Path(__file__).with_name('impact_data')
_cache = {}


def data(name):
    if name not in _cache:
        _cache[name] = json.loads((DATA / f'{name}.json').read_text(encoding='utf-8'))
    return _cache[name]


EQUIPMENT = ['코터', '롤프레스', '슬리터', '노칭기', '건식 코터']
_EQ_WORDS = [('건식', '건식 코터'), ('롤프레스', '롤프레스'), ('롤 프레스', '롤프레스'), ('압연', '롤프레스'),
             ('슬리터', '슬리터'), ('슬리팅', '슬리터'), ('노칭', '노칭기'), ('코터', '코터'), ('코팅', '코터')]


def equipment_of(name):
    """프로젝트 이름에서 표준공정표 장비를 고른다. 해당 없으면 None (영향 분석은 하되 장비 기준은 코터로 가정)."""
    n = str(name or '')
    return next((eq for w, eq in _EQ_WORDS if w in n), None)


def full_equipment(eq):
    return eq if eq == '건식 코터' else '전극 ' + (eq or '코터')


# ---------------- 일정: 표준공정표 + CPM (시뮬레이션 HTML의 cpm()과 같은 규칙) ----------------
def dur(v):
    if v in (None, '', '–', '-'):
        return None
    return 1 if v == '시점' else int(v)


_PRED = re.compile(r'([A-D]\d\d) (완료|시작)\s*(과 동시|(\d+)일 후|후)')
_LONG = re.compile(r'^C(0[2-9]|1[0-5])$')


def cpm(rows, ei, start0, acts=None, early=True, base=None):
    """앞으로 계산(forward pass). 날짜는 정수(date.toordinal). acts: code→{as,af,fs,ff} 실적·예정.
    early=False면 기준선보다 앞당기지 않는다(기준 유지)."""
    out = {}
    longs = [r['c'] for r in rows if _LONG.match(r['c'])]
    for _ in range(4):
        for r in rows:
            d = dur(r['d'][ei]); na = d is None; s = start0; drv = '시작'
            for t in [x.strip() for x in str(r.get('p') or '').split(',') if x.strip()]:
                v = None; who = ''
                if t.startswith('장납기 품목 완료'):
                    for c in longs:
                        o = out.get(c)
                        if o and not o['na'] and (v is None or o['e'] + 1 > v):
                            v = o['e'] + 1; who = c
                else:
                    m = _PRED.search(t)
                    if not m:
                        continue
                    o = out.get(m.group(1))
                    if not o or o['na']:
                        continue
                    n = int(m.group(4)) if m.group(4) else None
                    v = o['e'] + (n if n else 1) if m.group(2) == '완료' else o['s'] + (n or 0)
                    who = m.group(1)
                if v is not None and v > s:
                    s = v; drv = who
            if not early and base and r['c'] in base and s < base[r['c']]['s']:
                s = base[r['c']]['s']; drv = '기준 유지'
            a = (acts or {}).get(r['c']); e = s + (0 if na else d) - 1; how = ''
            if a:
                if a.get('as') is not None:
                    s = a['as']; drv = a.get('why') or '실적'; how = '실적'
                elif a.get('fs') is not None and a['fs'] >= s:
                    s = a['fs']; drv = a.get('why') or '예정'; how = '예정'
                net = s + (0 if na else d) - 1
                if a.get('af') is not None:
                    e = a['af']; how = '실적'
                    if s > e:
                        s = e - (0 if na else d) + 1
                elif a.get('ff') is not None and a['ff'] >= net:
                    e = a['ff']; how = how or '예정'; drv = a.get('why') or drv
                else:
                    e = net
            out[r['c']] = {'s': s, 'e': e, 'na': na, 'drv': drv, 'how': how}
    return out


MILESTONES = [('FAT (공장 검수)', 'D01'), ('출하', 'D03'), ('현장 입고·납품', 'D05'), ('SAT', 'D19'), ('인수', 'D20')]
_MS_WORDS = [(('공장 검수', 'FAT', '사내 검수'), 'D01'), (('출하', '선적'), 'D03'),
             (('납품', '입고', '반입'), 'D05'), (('SAT', '현장 검수'), 'D19'), (('인수', '양산'), 'D20')]
STAGES = ['수주/사양협의', '설계(기구/전장)', '구매/제작', '조립/사내시운전(FAT)', '현장셋업(SAT)', '양산/CS']


def stage_index_of_code(c):
    k, n = c[0], int(c[1:])
    if k == 'A':
        return 0
    if k == 'B':
        return 1
    if k == 'C':
        return 3 if n >= 20 else 2
    if k == 'D':
        return 3 if n == 1 else 5 if n == 20 else 4
    return 0


def milestone_code(title):
    t = str(title or '')
    return next((code for words, code in _MS_WORDS if any(w in t for w in words)), None)


def parse_day(v):
    m = re.search(r'(\d{4})[-.](\d{1,2})[-.](\d{1,2})', str(v or ''))
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).toordinal() if m else None


def iso(n):
    return date.fromordinal(n).isoformat() if n else None


def schedule_events(events):
    """납기 분류 변경이력 → 마일스톤별 (최초 합의일, 현재 합의일, 근거)."""
    out = {}
    for e in sorted(events, key=lambda e: (e.get('effective_date') or '', e.get('created_at') or '')):
        if e.get('category') != '납기' or e.get('review_state') == '제외':
            continue
        code = milestone_code(e.get('title'))
        day = parse_day(e.get('after'))
        if not code or not day or e.get('business_state') not in ('확정', '요청'):
            continue
        cur = out.setdefault(code, {'code': code, 'title': e['title'], 'first': None, 'current': None, 'events': []})
        if e['business_state'] == '확정':
            prev = parse_day(e.get('before'))
            if cur['first'] is None:
                cur['first'] = prev or day
            cur['current'] = day
        cur['events'].append({'id': e['id'], 'state': e['business_state'], 'before': e.get('before'), 'after': e.get('after'),
                              'date': e.get('effective_date'), 'quote': (e.get('quotes') or [''])[0]})
    return {k: v for k, v in out.items() if v['current']}


def build_plan(project, events, meetings, stage_now, today=None, settings=None):
    """프로젝트 기준선(최초 합의)과 현재 예측. 반환값은 화면과 결론 카드의 일정 근거."""
    settings = settings or {}
    std = data('std_plan'); rows = std['rows']
    eq = settings.get('equipment') or equipment_of(project.get('name')) or '코터'
    ei = std['eqs'].index(eq) if eq in std['eqs'] else 0
    buffer = int(settings.get('buffer', std.get('buffer', 14)))
    today = today or date.today().toordinal()
    sched = schedule_events(events)
    b0 = cpm(rows, ei, 1, None, True)
    # 기준점: 납기 변경이력의 최초 합의일 > 첫 회의 날짜(그 회의 단계의 첫 공정 시작) > 오늘 사양 승인
    anchor = None
    for _, code in MILESTONES:
        if code in sched:
            anchor = (code, sched[code]['first'], f"{sched[code]['title']} 최초 합의일 {iso(sched[code]['first'])}"); break
    if not anchor and meetings:
        first = meetings[0]; st = first.get('_stage')
        k = STAGES.index(st) if st in STAGES else 0
        code = next(r['c'] for r in rows if stage_index_of_code(r['c']) == k and dur(r['d'][ei]) is not None)
        anchor = (code, parse_day(first.get('date')) or today, f"첫 회의({first.get('date')}) 단계 '{STAGES[k]}' 시작으로 가정")
    if not anchor:
        anchor = ('A12', today, '회의록이 없어 오늘을 사양 승인일로 가정')
    code, day, note = anchor
    shift = day - b0[code]['s']
    base = {k: {**v, 's': v['s'] + shift, 'e': v['e'] + shift} for k, v in b0.items()}
    # 현재 예측: 기준선 + 회의록에 합의된 마일스톤 날짜(합의일은 고정). 진행 단계 이전 공정은 끝난 것으로만 표시한다.
    acts = {}
    k_now = STAGES.index(stage_now) if stage_now in STAGES else None
    if k_now is not None:
        for r in rows:
            b = base[r['c']]
            if not b['na'] and stage_index_of_code(r['c']) < k_now and b['e'] <= today:
                acts[r['c']] = {'as': b['s'], 'af': b['e'], 'why': '이전 단계 완료로 봄'}
    conflicts = []
    for c, v in sched.items():
        span = 0 if base[c]['na'] else base[c]['e'] - base[c]['s']
        why = f"회의록 합의 {v['title']} {iso(v['current'])}"
        if v['first'] < base[c]['s']:
            # 표준 공정 기간보다 짧게 합의된 날짜: 합의를 고정한다(표준표가 이 프로젝트에 맞지 않는 구간).
            acts[c] = {'as': v['current'], 'af': v['current'] + span, 'why': why}
            conflicts.append({'code': c, 'title': v['title'], 'agreed': iso(v['first']), 'standard': iso(base[c]['s']), 'days': base[c]['s'] - v['first']})
        else:
            # 합의일은 예정으로 둔다: 앞 공정이 늦어지면 함께 밀린다.
            acts[c] = {'fs': v['current'], 'ff': v['current'] + span, 'why': why}
    cur = cpm(rows, ei, base[rows[0]['c']]['s'], acts, False, base)
    # 계약 기준: 고객과 합의한 최초 날짜가 있으면 그 날짜, 없으면 기준선 인수일 + 여유
    contract = next(((c, sched[c]['first'], f"{sched[c]['title']} 최초 합의") for _, c in reversed(MILESTONES) if c in sched), None)
    if not contract:
        contract = ('D20', base['D20']['s'] + buffer, f'기준선 인수일 + 납기 여유 {buffer}일 (가정)')
    ccode, cday, cnote = contract
    slack = cday - cur[ccode]['s']
    names = {r['c']: r['n'] for r in rows}
    stage_check = None
    if k_now is not None and meetings:
        last = parse_day(meetings[-1].get('date'))
        ends = [base[r['c']]['e'] for r in rows if stage_index_of_code(r['c']) == k_now and not base[r['c']]['na']]
        if last and ends and last > max(ends) + 7:
            stage_check = {'stage': stage_now, 'plan_end': iso(max(ends)), 'last_meeting': iso(last), 'days': last - max(ends)}
    critical = []
    c = ccode
    for _ in range(80):
        critical.append(c); d = cur[c]['drv']
        if not re.match(r'^[A-D]\d\d$', str(d)):
            break
        c = d
    return {
        'equipment': eq, 'equipment_index': ei, 'equipment_guessed': not settings.get('equipment') and equipment_of(project.get('name')) is None,
        'anchor': {'code': code, 'name': names[code], 'date': iso(day), 'note': note},
        'contract': {'code': ccode, 'name': names[ccode], 'date': iso(cday), 'note': cnote},
        'forecast': {'code': ccode, 'date': iso(cur[ccode]['s'])}, 'slack': slack, 'buffer': buffer,
        'stage': stage_now, 'today': iso(today), 'conflicts': conflicts,
        'milestones': [{'name': n, 'code': c2, 'base': iso(base[c2]['e']), 'forecast': iso(cur[c2]['e']),
                        'delta': cur[c2]['e'] - base[c2]['e'], 'agreed': iso(sched[c2]['current']) if c2 in sched else None,
                        'why': (f"선행 {cur[c2]['drv']} {names[cur[c2]['drv']]}" if cur[c2]['drv'] in names else cur[c2]['drv'] if cur[c2]['drv'] != '시작' else '')} for n, c2 in MILESTONES],
        'stage_check': stage_check,
        'critical': [{'code': x, 'name': names[x], 'start': iso(cur[x]['s']), 'end': iso(cur[x]['e']), 'why': cur[x]['drv']}
                     for x in reversed(critical)][-8:],
        'schedule_events': list(sched.values()),
        '_rows': rows, '_ei': ei, '_base': base, '_acts': acts, '_cur': cur, '_contract': (ccode, cday),
    }


def delay_effect(plan, code, days, today=None):
    """공정 code가 지금 예측보다 days일 늦게 끝나면 계약 기준 마일스톤이 며칠 늦어지는가 (CPM 재계산)."""
    rows, ei, base, acts, cur = plan['_rows'], plan['_ei'], plan['_base'], dict(plan['_acts']), plan['_cur']
    ccode, cday = plan['_contract']
    if days <= 0:
        return {'shift': 0, 'late': max(0, cur[ccode]['s'] - cday), 'forecast': iso(cur[ccode]['s'])}
    a = dict(acts.get(code, {})); a.pop('af', None); a['ff'] = cur[code]['e'] + days; acts[code] = a
    nxt = cpm(rows, ei, base[rows[0]['c']]['s'], acts, False, base)
    return {'shift': nxt[ccode]['s'] - cur[ccode]['s'], 'late': max(0, nxt[ccode]['s'] - cday), 'forecast': iso(nxt[ccode]['s'])}


def float_days(plan, code, limit=120):
    """이 공정이 며칠까지 늦어져도 계약 기준 마일스톤의 현재 예측이 더 밀리지 않는가 (계약일을 이미 넘긴 경우 포함)."""
    late0 = delay_effect(plan, code, 0)['late']
    for d in range(1, limit + 1):
        e = delay_effect(plan, code, d)
        if e['shift'] > 0 and e['late'] > late0 or e['late'] > late0:
            return d - 1
    return limit


def issue_activity(plan, problem):
    """문제가 드러나는 공정. 그 공정이 이미 끝난 시점이면 현재 단계의 마지막 공정으로 옮긴다."""
    cur, rows = plan['_cur'], plan['_rows']
    code = (problem or {}).get('주로 드러나는 공정', '')[:3] if problem else ''
    today = date.fromisoformat(plan['today']).toordinal()
    if code in cur and cur[code]['e'] >= today:
        return code
    k = STAGES.index(plan['stage']) if plan['stage'] in STAGES else None
    cands = [r['c'] for r in rows if not cur[r['c']]['na'] and (k is None or stage_index_of_code(r['c']) == k)]
    later = [c for c in cands if cur[c]['e'] >= today] or cands
    return max(later, key=lambda c: cur[c]['e']) if later else rows[-1]['c']


# ---------------- 문제 유형 연결 · 원인조치 도구 ----------------
def _tokens(s):
    return [w for w in re.sub(r'[(),.·/]', ' ', str(s or '')).split() if len(w) > 1]


def _sim(a, b):
    A = set(_tokens(a)); B = _tokens(b)
    return sum(1 for w in B if w in A or any(w in x or x in w for x in A if len(x) > 1)) / len(B) if B else 0


def match_problem(event, eq):
    kn = data('knowledge'); full = full_equipment(eq)
    text = ' '.join([event.get('title', ''), event.get('after', ''), *(event.get('quotes') or [])])
    best = None
    for p in kn['문제유형']:
        if p['장비'] != full:
            continue
        item = str(p.get('측정 항목 (단위)', '')).split(' (')[0]
        score = max(_sim(text, item), _sim(text, p['문제']))
        if score >= .5 and (not best or score > best[0]):
            best = (score, p)
    return best[1] if best else None


def won(v):
    v = float(v or 0)
    if not v:
        return '없음'
    return (f'{v / 1e8:.2f}'.rstrip('0').rstrip('.') + '억 원') if v >= 1e8 else f'{round(v / 1e4):,}만 원'


def facts_for(event, problem, plan, cause='', tried='', similar=()):
    """결론 카드의 근거. 모든 숫자는 여기서 계산한다."""
    kn = data('knowledge'); eq = full_equipment(plan['equipment'])
    kb = {k['비용 ID']: k for k in kn['비용기준']}
    con = next((float(k['금액']) for k in kn['비용기준'] if k['비용 ID'] == 'K12' and k['장비'] == eq), 0)
    rate = float(kb.get('K01', {}).get('금액', .1)); cap = float(kb.get('K14', {}).get('금액', 10))
    per_day = round(con * 1e4 * rate / 100); cap_w = round(con * 1e4 * cap / 100)
    act_code = issue_activity(plan, problem)
    names = {r['c']: r['n'] for r in plan['_rows']}
    fl = max(0, float_days(plan, act_code))
    base_late = delay_effect(plan, act_code, 0)['late']
    acts = []; causes = []
    if problem:
        rows = [r for r in kn['원인조치'] if r['문제 ID'] == problem['문제 ID']]
        for c in dict.fromkeys(r['원인'] for r in rows):
            fail = next((r for r in rows if tried and r['원인'] == c and _sim(tried, r['조치']) >= .6), None)
            causes.append({'원인': c, '진술 일치도': round(_sim(cause, c), 2) if cause else 0,
                           '효과 없던 조치와의 관계': '-' if not fail else ('이 원인이면 그 조치는 효과 없음 → 이 원인 가능성 높음'
                                                              if fail['이 원인일 때 결과'] == '효과 없음' else '이 원인이면 그 조치로 해결됐어야 함 → 이 원인 가능성 낮음')})
        for r in rows:
            d = int(r.get('일정 영향 (일)') or 0); k = kb.get(r.get('비용 ID'))
            cost = r.get('비용 (원)') or (float(k['금액']) * 1e4 if k and str(k.get('단위', '')).startswith('만원') else 0)
            eff = delay_effect(plan, act_code, d)
            extra = max(0, eff['late'] - base_late)
            lds = min(extra * per_day, cap_w)
            acts.append({'행 ID': r['행 ID'], '원인': r['원인'], '조치': r['조치'], '이 원인일 때 결과': r['이 원인일 때 결과'],
                         '조치 이유': r.get('조치 이유', ''), '일정 영향 (일)': d, '추가 지연 (일)': extra,
                         '인수 예측일': eff['forecast'], '비용 (원)': int(cost), '비용 표시': won(cost),
                         '부담 주체': k['부담 주체 기본값'] if k else '(비용 없음)', '지체상금 위험 (원)': int(lds),
                         '지체상금 표시': won(lds), '이미 시도·효과 없음': '예' if tried and _sim(tried, r['조치']) >= .6 else '아니오',
                         '관련 품명': r.get('관련 품명', '')})
    hist = next((h for h in kn['고장요약'] if problem and h['문제 ID'] == problem['문제 ID']), None)
    return {
        '문제': {'ID': problem['문제 ID'], '문제': problem['문제'], '기준': problem.get('기준'), '장비': problem['장비'],
                 '관련 품명': problem.get('관련 품명')} if problem else {'ID': None, '문제': event.get('title'), '장비': eq},
        '회의록': {'항목': event.get('title'), '기준 또는 이전': event.get('before') or '', '측정값 또는 현상': event.get('after') or '',
                 '상태': event.get('business_state'), '근거 문장': (event.get('quotes') or [''])[0][:200], '원인 진술': cause or '(없음)',
                 '효과 없던 조치': tried or '(없음)'},
        '일정': {'현재 진행 단계': plan['stage'] or '(판정 없음)', '영향 공정': f"{act_code} {names[act_code]}",
                 '계약 기준': f"{plan['contract']['name']} {plan['contract']['date']}", '현재 예측': plan['forecast']['date'],
                 '납기 여유 (일)': plan['slack'], '현재 지연 (일)': base_late, '이 공정의 여유 (일)': fl,
                 '지체상금 (원/일)': per_day, '지체상금 표시 (일)': won(per_day), '지체상금 상한 (원)': cap_w},
        '원인 후보': causes, '조치 후보': acts,
        '과거 고장이력': {'건수': hist['건수'], '주요 원인': hist['주요 원인']} if hist else {'건수': 0},
        '다른 프로젝트 해결 이력': [{'항목': x['title'], '경과': x['path'], '근거 문장': x['quote']} for x in similar],
    }


def verdict(F):
    """판정은 규칙으로 정한다 (AI가 바꾸지 않음)."""
    acts = [a for a in F['조치 후보'] if a['이 원인일 때 결과'] == '해결' and a['이미 시도·효과 없음'] == '아니오']
    best_late = min((a['추가 지연 (일)'] for a in acts), default=None)
    slack = F['일정']['납기 여유 (일)']; fl = F['일정']['이 공정의 여유 (일)']
    if slack < 0:
        extra = f" 가장 빠른 조치는 {best_late}일을 더합니다." if best_late else (" 이 문제의 조치는 추가 지연 없이 가능합니다." if acts else "")
        return {'level': 'high', 'label': '납기 지연', 'why': f"현재 예측이 계약 기준보다 {-slack}일 늦습니다." + extra}
    if best_late is not None and best_late > 0:
        return {'level': 'high', 'label': '납기 위험', 'why': f"가장 빠른 조치도 계약 기준일을 {best_late}일 더 넘깁니다."}
    if not acts:
        return {'level': 'mid', 'label': '확인 필요', 'why': f"등록된 원인·조치 표가 없습니다. 이 공정은 {fl}일까지 늦어져도 계약일을 지킵니다."}
    if fl < 7:
        return {'level': 'mid', 'label': '주의', 'why': f"조치는 계약일 안에 가능하지만 이 공정의 여유가 {fl}일뿐입니다."}
    return {'level': 'low', 'label': '관리 가능', 'why': f"계약일 안에 조치 가능하고 이 공정의 여유가 {fl}일입니다."}


def rule_answer(F):
    cs = sorted(F['원인 후보'], key=lambda x: -((2 if '높음' in x['효과 없던 조치와의 관계'] else -2 if '낮음' in x['효과 없던 조치와의 관계'] else 0) + x['진술 일치도']))
    rec = []
    for c in cs:
        for x in sorted([a for a in F['조치 후보'] if a['원인'] == c['원인'] and a['이 원인일 때 결과'] == '해결' and a['이미 시도·효과 없음'] == '아니오'],
                        key=lambda a: (a['추가 지연 (일)'], a['일정 영향 (일)'], a['비용 (원)'])):
            if all(r['행 ID'] != x['행 ID'] for r in rec):
                rec.append({'행 ID': x['행 ID'], '이유': f"원인을 '{c['원인']}'(으)로 볼 때 해결로 기록된 조치. 일정 {x['일정 영향 (일)']}일, 비용 {x['비용 표시'] if x['비용 (원)'] else '없음'}."})
    check = [f"원인 후보가 {len(cs)}개입니다. 같은 조치라도 원인에 따라 결과가 갈리므로 조치 전에 원인을 측정으로 구분하세요."] if len(cs) > 1 else []
    if not F['조치 후보']:
        check.append('이 문제는 원인·조치 표에 없습니다. 원인과 조치를 회의에서 정해 기록하세요.')
    top = cs[0] if cs else None
    return {'원인 판단': f"'{top['원인']}' 가능성이 가장 높음" if top else '원인 후보 없음', '추천': rec[:3], '확인할 것': check}


def prompt(F, v):
    return ('너는 2차전지 전극 장비 회사(PNT)의 프로젝트 판단 보조다. 아래 도구 결과는 회의록 기록과 회사 기준표로 코드가 계산한 사실이다.\n'
            '규칙: 1) 도구 결과의 조치 후보 행 ID만 추천한다. 2) 숫자(일수·금액·건수·날짜)는 도구 결과에 있는 값만 그대로 쓴다. 계산하거나 지어내지 않는다. '
            "3) '이미 시도·효과 없음'이 '예'인 조치는 추천하지 않는다. 4) 원인이 불확실하면 '확인할 것'에 구분 방법을 쓴다. "
            f"5) 판정은 '{v['label']}'로 이미 정해졌다. 바꾸지 말고 그 이유를 설명한다. 6) 결정이 필요한 사항과 그 결정을 할 쪽(고객사/PNT/협력사)을 쓴다.\n"
            '설명 없이 JSON만: {"요약":"두 문장 이내","원인 판단":"한두 문장","추천":[{"행 ID":"R..","이유":"한두 문장"}],"결정 필요":["..."],"확인할 것":["..."]}\n'
            '도구 결과:\n' + json.dumps(F, ensure_ascii=False, separators=(',', ':')))


def verify(ans, F):
    bad = []
    if not isinstance(ans, dict):
        return ['형식 오류']
    ids = {a['행 ID']: a for a in F['조치 후보']}
    for r in ans.get('추천') or []:
        if not isinstance(r, dict) or r.get('행 ID') not in ids:
            bad.append(f"없는 행 ID {r.get('행 ID') if isinstance(r, dict) else r}")
        elif ids[r['행 ID']]['이미 시도·효과 없음'] == '예':
            bad.append(f"{r['행 ID']}는 이미 효과 없던 조치")
    if F['조치 후보'] and not ans.get('추천'):
        bad.append('추천이 비어 있음')
    facts = re.sub(r',(?=\d{3})', '', json.dumps(F, ensure_ascii=False))
    text = re.sub(r'"행 ID":\s*"R\d+"', '', json.dumps(ans, ensure_ascii=False))
    for m in re.finditer(r'\d[\d,]*(?:\.\d+)?', text):
        v = m.group(0).replace(',', '')
        if len(v) > 1 and v not in facts:
            bad.append(f'도구 결과에 없는 숫자 {m.group(0)}')
    return bad


def parse_answer(text):
    s = text.find('{'); e = text.rfind('}')
    return json.loads(text[s:e + 1]) if s >= 0 and e > s else None


# ---------------- 회의록 기록에서 분석 대상 고르기 ----------------
def subject_key(e):
    return (e.get('category'), re.sub(r'[\s·_().\-]', '', str(e.get('title') or '')).casefold())


def latest_by_subject(events):
    out = {}
    for e in sorted(events, key=lambda e: (e.get('effective_date') or '', e.get('created_at') or '')):
        out[subject_key(e)] = e
    return list(out.values())


def issues_of(events):
    """결론 카드 대상: 품질 분류 기록(주제별 최신)과, 날짜가 늦춰진 납기 기록."""
    out = []
    for e in latest_by_subject([e for e in events if e.get('review_state') != '제외']):
        if e.get('category') == '품질':
            out.append({'kind': '품질', 'event': e, 'open': e.get('business_state') != '확정'})
        elif e.get('category') == '납기':
            a, b = parse_day(e.get('after')), parse_day(e.get('before'))
            if a and b and a > b:
                out.append({'kind': '일정 지연', 'event': e, 'open': True, 'days': a - b})
    return out


def similar_history(events_all, project_id, event):
    """다른 프로젝트에서 같은 주제가 보류·요청을 거쳐 확정된 이력 (간단한 낱말 비교)."""
    text = ' '.join([event.get('title', ''), *(event.get('quotes') or [])])
    groups = {}
    for e in events_all:
        if e['project_id'] == project_id or e.get('review_state') == '제외':
            continue
        groups.setdefault((e['project_id'], subject_key(e)), []).append(e)
    out = []
    for (pid, _), es in groups.items():
        es.sort(key=lambda e: (e.get('effective_date') or '', e.get('created_at') or ''))
        states = [e['business_state'] for e in es]
        if es[-1]['business_state'] != '확정' or not any(s in ('보류', '요청') for s in states[:-1]):
            continue
        score = _sim(text, es[-1]['title'] + ' ' + ' '.join(es[-1].get('quotes') or []))
        if score >= .3:
            out.append((score, {'project_id': pid, 'title': es[-1]['title'], 'path': ' → '.join(f"{e['business_state']} {e.get('after') or ''}".strip() for e in es),
                                'result': es[-1].get('after'), 'date': es[-1].get('effective_date'), 'quote': (es[-1].get('quotes') or [''])[0][:160]}))
    return [x for _, x in sorted(out, key=lambda x: -x[0])[:2]]


def public_plan(plan):
    return {k: v for k, v in plan.items() if not k.startswith('_')}


# ---------------- 회의록 원문에서 품질 문제 감지 (AI 추출이 놓친 경우의 규칙 보완) ----------------
_Q_HIT = re.compile(r'기준(?:을|치를|값을)?\s*(?:넘|초과|벗어|이탈)|기준\s*(?:에\s*)?미달|불량(?:이|가)?\s*(?:발생|났)|파단(?:이|가)?\s*(?:발생|났)|크랙(?:이|가)?\s*(?:발생|생)')
_Q_SUBJ = re.compile(r'([가-힣A-Za-z0-9·\- ]{2,40}?)\s*(?:이|가|은|는)\s*(?:기준|불량|파단|크랙)')
_Q_OK = re.compile(r'기준\s*(?:을|이내|안으로)?\s*(?:충족|만족|통과|들어왔|이내로)|해결(?:했|됨|되었)|재발\s*없')


def _subject(text):
    body = re.sub(r'^\s*\[[^\]]*\]\s*', '', text)
    m = _Q_SUBJ.search(body)
    if not m:
        return None
    words = [w for w in re.split(r'\s+', m.group(1).strip()) if w and w not in ('중', '시', '후', '때', '전')]
    words = [w for w in words if not w.endswith(('을', '를', '자', '고', '서', '면'))] or words
    return ' '.join(words[-2:]) if words else None


def detected_quality(meetings, events):
    """원문 줄에서 '기준을 넘었다/미달/불량 발생'을 찾아 품질 이슈 후보를 만든다(변경이력에 같은 주제의 품질 기록이 없을 때만).
    이후 회의에서 같은 주제가 기준 충족·해결로 나오면 해결로 본다. AI를 쓰지 않는다."""
    have = {e['project_id'] + '|' + re.sub(r'\s', '', e.get('title') or '') for e in events if e.get('category') == '품질'}
    found = {}
    for m in meetings:
        for line in m.get('lines') or []:
            t = str(line.get('text') or '')
            hit = None if re.match(r'^\s*(회의명|회의\s*제목|제목|안건명)\s*[:：]', t) else _Q_HIT.search(t)
            subj = None
            if hit:
                subj = _subject(t)
                if not subj:
                    pre = [w for w in re.sub(r'^\s*\[[^\]]*\]\s*', '', t[:hit.start()]).split() if w not in ('중', '시', '후', '때', '전')]
                    word = '' if '기준' in hit.group(0) else re.sub(r'(이|가)$', '', hit.group(0).split()[0])
                    pre = [re.sub(r'(이|가)$', '', w) for w in pre[-2:]]
                    subj = ' '.join([*pre, word] if word and (not pre or not pre[-1].endswith(word)) else pre).strip() or None
            key = m['project_id'] + '|' + re.sub(r'\s', '', subj or '')
            if subj and key not in have:
                if key not in found:
                    found[key] = {'id': f"q:{m['id']}:{line.get('id')}", 'project_id': m['project_id'], 'meeting_id': m['id'],
                                  'version': m.get('revision'), 'title': subj, 'category': '품질', 'before': '기준 이내',
                                  'after': '기준 미달' if '미달' in t else '기준 초과', 'business_state': '요청',
                                  'quotes': [re.sub(r'^\s*\[[^\]]*\]\s*', '', t).strip()], 'effective_date': (m.get('date') or '')[:10],
                                  'origin': '회의록 원문 감지 (규칙)', 'evidence': [line.get('id')]}
            elif key in found and _Q_OK.search(t):
                found[key]['business_state'] = '확정'; found[key]['after'] = '기준 충족 (후속 회의)'
    return list(found.values())
