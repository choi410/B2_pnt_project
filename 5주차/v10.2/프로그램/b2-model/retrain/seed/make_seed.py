"""재학습 시드 묶음: 처음부터 만든 가상 회의록과 정답(학습 전용).

검수된 가상 회의록 기록(review_log)이 아직 0건이라, 첫 어댑터(r0)를 만들 학습 데이터가 없다.
이 스크립트는 회사·장비·수치·문장을 모두 새로 조합한 가상 회의록을 만들고 정답을 함께 적는다.

  python make_seed.py --out seed_v1.json [--count 240] [--seed 11]

- 평가 묶음(easy·hard·견고성·헛짚음)과 숨김 v1·v2는 열지 않고 만든다. 겹침은 check_overlap.py 로 숫자만 확인한다.
- 정답 규칙은 평가 묶음 정답과 같다: 상태는 요청/합의/보류/철회, 보류·철회는 요청됐던 값을 새 값에 적는다,
  처음 정한 값은 이전 값을 비운다, 유지·시험 결과·일정 안내·인원은 변경이 아니다.
- 약점(돌려 말한 합의 → 요청으로 냄, 변경 아닌 숫자를 뽑음, '…로 부탁드립니다'를 합의로 봄)을 일부러 많이 넣는다.
- 형식은 평가 묶음 json 과 같다(topics: heading/pnt/customer/owner/due/note, truth: item/before/after/state).
  각 정답에 topic 번호(topic)를 더 적어 근거 줄을 찾는 데 쓴다.
"""
import argparse
import json
import random
import re
from pathlib import Path

COMPANIES = ['푸른솔소재', '도윤배터리', '은솔에너지', '바로셀', '청람머티리얼', '다래전지', '수린테크', '나린에너지',
             '연우소재', '고은배터리', '로운셀', '해담전지', '이음머티리얼', '단비에너지', '시온소재', '아라셀텍']

# 장비: (장비명, [(항목, 단위, 값 후보, 분류, 별칭)])
EQUIP = [
    ('전극 코터', [('코팅 폭', 'mm', list(range(480, 820, 10)), '사양', ['도공 폭']),
                ('코팅 속도', 'm/min', list(range(20, 85, 5)), '사양', ['도공 속도']),
                ('건조 온도', '℃', list(range(80, 145, 5)), '사양', []),
                ('로딩량 편차', '%', ['±1.0', '±1.2', '±1.5', '±1.8', '±2.0', '±2.5'], '요구사항', ['편차'])]),
    ('롤프레스', [('압연 속도', 'm/min', list(range(40, 130, 5)), '사양', ['프레스 속도']),
               ('압연 선압', 'ton/cm', ['2.4', '2.6', '2.8', '3.0', '3.2', '3.4', '3.6'], '사양', ['선압']),
               ('롤 갭 편차', '㎛', ['±1', '±2', '±3', '±4'], '요구사항', [])]),
    ('슬리터', [('슬리팅 폭', 'mm', list(range(40, 120, 2)), '사양', ['절단 폭']),
              ('권출 장력', 'N', list(range(60, 220, 10)), '사양', ['장력']),
              ('슬리팅 속도', 'm/min', list(range(60, 160, 10)), '사양', [])]),
    ('레이저 노칭기', [('레이저 출력', 'W', list(range(150, 420, 10)), '사양', ['출력']),
                 ('노칭 피치', 'mm', ['95', '100', '105', '110', '120', '130'], '사양', ['피치']),
                 ('절단 속도', 'm/s', ['0.8', '1.0', '1.2', '1.4', '1.6'], '사양', [])]),
    ('건조로', [('존 온도', '℃', list(range(90, 160, 5)), '사양', ['건조 온도']),
              ('배기 풍량', '㎥/min', list(range(20, 70, 2)), '사양', ['풍량']),
              ('통과 시간', '분', list(range(4, 16)), '사양', [])]),
    ('와인더', [('권취 장력', 'N', list(range(20, 90, 2)), '사양', ['장력']),
              ('정렬 편차', 'mm', ['±0.2', '±0.3', '±0.5', '±0.8'], '요구사항', ['사행']),
              ('권취 속도', 'm/min', list(range(40, 150, 10)), '사양', [])]),
    ('비전 검사기', [('검출 기준', '㎛', list(range(50, 210, 10)), '요구사항', ['검출 크기']),
                 ('카메라 대수', '대', list(range(2, 9)), '사양', ['카메라']),
                 ('검사 속도', 'm/min', list(range(30, 120, 10)), '사양', [])]),
]

# 받침에 맞춘 조사. 숫자·단위로 끝나면 읽는 소리로 정한다(110 → 백십 → 으로, 105 → 오 → 로).
_DIGIT_FINAL = {'0': True, '1': 'ㄹ', '2': False, '3': True, '4': False, '5': False, '6': True, '7': 'ㄹ', '8': 'ㄹ', '9': False}
_UNIT_FINAL = {'mm': False, 'm/min': True, '℃': False, '%': False, 'ton/cm': False, '㎛': False, 'N': True, 'W': False,
               'm/s': False, '㎥/min': True, '분': True, '대': False, '일': 'ㄹ'}


def _final(word):
    w = word.strip()
    for unit, f in _UNIT_FINAL.items():
        if w.endswith(unit):
            return f
    ch = w[-1]
    if '가' <= ch <= '힣':
        k = (ord(ch) - 0xAC00) % 28
        return False if k == 0 else ('ㄹ' if k == 8 else True)
    if ch.isdigit():
        digits = w.rstrip('0123456789')
        tail = w[len(digits):]
        if '.' in w.split()[-1] and not tail.endswith('0'):
            return _DIGIT_FINAL[tail[-1]]
        return True if tail.endswith('0') and len(tail) > 1 else _DIGIT_FINAL[tail[-1]]
    return False


def josa(word, pair):
    """pair: '을/를', '은/는', '이/가', '으로/로'"""
    f = _final(word)
    a, b = pair.split('/')
    if pair == '으로/로':
        return word + ('으로' if f is True else '로')
    return word + (a if f else b)

OWNERS = ['가상 설계', '가상 제어', '가상 기계', '가상 품질', '가상 영업', '']
MONTHS = list(range(1, 13))


def fmt(v, unit):
    v = str(v)
    return f'{v} {unit}' if unit not in ('분', '대') else f'{v}{unit}'


def pick_pair(rng, values):
    a, b = rng.sample(values, 2)
    return str(a), str(b)


# 문장 틀. {i}=항목, {a}=이전 값, {b}=새 값(단위 포함), {bn}=새 값 숫자만
REQ = [  # 요청 (고객 요청, 아직 수락 없음). 틀은 모두 (pnt 발언, 고객사 발언) 순서
    ('설계 검토 후 다음 회의에서 회신드리겠습니다.', '{i_eul} {a}에서 {b_ro} 바꿔 주셨으면 합니다.'),
    ('가능 여부 검토하겠습니다.', '양산 조건 때문에 {i} {b}까지 가능한지 확인 부탁드립니다. 지금은 {a}입니다.'),
    ('부품 사양 확인해 보고 말씀드리겠습니다.', '{i} {a}는 부족합니다. {b} 수준으로 맞춰 주실 수 있습니까?'),
    ('요청 접수했습니다. 영향 검토 중입니다.', '{i} {a} → {b} 변경 요청드립니다.'),
]
REQ_PNT = [  # PNT가 요청을 전달받았다고 말하고 고객이 '부탁'만 하는 경우 → 요청 (합의 아님)
    ('{i_eul} {a}에서 {b_ro} 바꿔 달라는 요청 받았습니다. 검토하겠습니다.', '네 {bn_ro} 부탁드립니다.'),
    ('{i} {b} 요청 건은 내부 검토 중입니다.', '네, {b_ro} 잘 부탁드립니다.'),
    ('{i_eul} {b_ro} 하자는 의견 받았습니다. 구조 검토가 필요합니다.', '빠른 검토 부탁드립니다.'),
]
AGREE_EXPLICIT = [
    ('{i} {a}에서 {b_ro} 변경하는 것으로 확정합니다.', '네, 확정입니다.'),
    ('{i} {b} 적용 건 승인 요청드립니다.', '{b_ro} 승인합니다.'),
    ('{i_eun} {b_ro} 합의했습니다. 기존 {a} 도면은 개정하겠습니다.', '네 합의 내용 맞습니다.'),
]
AGREE_INDIRECT = [  # 돌려 말한 합의: 제안 + 수락
    ('{i} {b_ro} 가는 안을 드립니다. 기존 {a} 대비 시험 결과 문제 없었습니다.', '좋습니다. 그걸로 진행해 주세요.'),
    ('시험해 보니 {i} {b}에서도 품질 이상 없습니다.', '결과 괜찮네요. {bn_ro} 바꾸는 걸로 하시죠.'),
    ('{i_eul} {a}에서 {b_ro} 바꾸는 안 자료 공유드렸습니다.', '검토해 봤는데 문제없겠네요. 그 안대로 바꿔 주세요.'),
    ('{i} {b_ro} 맞추면 타 공정 영향도 없습니다.', '네, {b_ro} 하시죠. 기존 {a} 사양서는 폐기하겠습니다.'),
    ('{i} {b} 안으로 정리하겠습니다.', '그렇게 가시죠.'),
]
HOLD = [
    ('{i_eul} {a}에서 {b_ro} 바꾸는 안은 내구 시험 결과 보고 정하겠습니다.', '알겠습니다. 다음 회의에서 다시 보죠.'),
    ('{i} {b} 건은 비용 영향이 있어 이번에는 결정하지 않겠습니다.', '네, 견적 나오면 다시 논의하겠습니다.'),
    ('{i} {b} 요청은 라인 일정 때문에 잠시 미루겠습니다.', '보류로 해 두죠.'),
]
WITHDRAW = [
    ('알겠습니다. {i} 변경 설계는 중단하겠습니다.', '지난번 말씀드린 {i} {a} → {b} 변경은 없던 걸로 하겠습니다. {a} 그대로 가겠습니다.'),
    ('{i} {b} 요청 철회로 이해하겠습니다.', '네, 내부 사정으로 {b} 건은 취소합니다.'),
    ('{i_eul} {b_ro} 바꾸는 건 어떻게 할까요?', '그건 안 하는 걸로 하겠습니다. 지금 {a_ro} 충분합니다.'),
]
INITIAL = [  # 처음 정하는 값(이전 값 없음)
    ('신규 설비라 {i_eun} {b_ro} 설계하겠습니다.', '네, {b_ro} 확정해 주세요.'),
    ('{i} 사양은 {b_ro} 제안드립니다.', '좋습니다, 그렇게 하시죠.'),
]
INITIAL_REQ = [
    ('{i} 사양을 정해야 합니다.', '{i_eun} {b_ro} 해 주셨으면 합니다. 내부 검토 후 확정하겠습니다.'),
]
# 변경이 아닌 숫자·문장 (정답 없음)
KEEP = [
    ('{i} {a}는 현행대로 유지합니다.', '네.'),
    ('{i_eun} 기존과 동일하게 {a_ro} 갑니다.', '확인했습니다.'),
    ('{i} {a} 변동 없습니다.', '네 유지해 주세요.'),
    ('지난번 합의한 {i} {a} 그대로입니다.', '맞습니다.'),
]
MEASURE = [
    ('{i} 측정 결과 {m}, 기준 이내입니다.', '좋습니다.'),
    ('시운전에서 {i} 평균 {m_ro} 나왔습니다.', '데이터 공유 감사합니다.'),
    ('가동률 {p}%, 비가동 {h}시간입니다.', '좋네요.'),
    ('불량률 {q}%로 지난달과 비슷합니다.', '계속 모니터링 부탁드립니다.'),
    ('검수 항목 {n}개 중 {n}개 합격했습니다.', '수고하셨습니다.'),
]
SCHEDULE = [
    ('다음 정기 회의는 {mo}월 {d}일 {hh}시로 잡겠습니다.', '네.'),
    ('입회 검사는 {mo}월 {d}일 예정입니다.', '참석 인원은 {k}명입니다.'),
    ('운영자 교육 {k}명 완료했습니다.', '감사합니다.'),
]
DUE_REQ = [  # 납기 변경
    ('출하 일정 {mo}월 {d}일을 {mo2}월 {d2_ro} 당겨 주실 수 있을까요?', '자재 입고 일정 보고 회신드리겠습니다.', '요청'),
    ('출하 일정은 {mo}월 {d}일에서 {mo2}월 {d2_ro} 변경하는 것으로 확정합니다.', '네, 확정입니다.', '합의'),
]


def build(count, seed):
    rng = random.Random(seed)
    docs = []
    stats = {'요청': 0, '합의': 0, '보류': 0, '철회': 0, 'nochange_topics': 0}
    projects = []
    for c in COMPANIES:
        for eq in rng.sample(EQUIP, 3):
            projects.append((f'{c} {eq[0]} {rng.randint(1, 5)}호기', eq))
    for n in range(count):
        project, (equipment, params) = projects[n % len(projects)]
        mo = rng.choice(MONTHS); dd = rng.randint(1, 28)
        topics, truth = [], []
        n_topics = rng.choice([1, 2, 2, 3, 3, 3, 4, 5])
        no_change_doc = rng.random() < 0.15
        used = set()
        for t in range(n_topics):
            free = [p for p in params if p[0] not in used]
            kind = 'nochange' if no_change_doc else rng.choices(
                ['req', 'req_pnt', 'agree_x', 'agree_i', 'hold', 'withdraw', 'initial', 'initial_req', 'keep', 'measure',
                 'schedule', 'due'],
                [10, 6, 6, 14, 6, 5, 3, 2, 8, 8, 6, 3])[0]
            if kind == 'nochange':
                kind = rng.choice(['keep', 'measure', 'schedule'])
            if kind in ('req', 'req_pnt', 'agree_x', 'agree_i', 'hold', 'withdraw', 'initial', 'initial_req', 'keep', 'measure') and not free:
                kind = 'schedule'
            heading = f'{t + 1}. '
            owner = rng.choice(OWNERS)
            due = f'{rng.choice(MONTHS)}/{rng.randint(1, 28)}' if owner and rng.random() < 0.6 else ''
            note = ''
            if kind == 'schedule':
                pnt, cust = rng.choice(SCHEDULE)
                v = dict(mo=rng.choice(MONTHS), d=rng.randint(1, 28), hh=rng.choice([10, 13, 14, 15]), k=rng.randint(2, 6))
                topics.append(dict(heading=heading + rng.choice(['일정', '기타', '다음 회의', '교육']), pnt=pnt.format(**v),
                                   customer=cust.format(**v), owner='', due='', note=''))
                stats['nochange_topics'] += 1
                continue
            if kind == 'due':
                pnt, cust, state = rng.choice(DUE_REQ)
                m1, m2 = sorted(rng.sample(MONTHS, 2))
                v = dict(mo=m2, d=rng.randint(1, 28), mo2=m1, d2=rng.randint(1, 28))
                v['d2_ro'] = josa(f"{v['d2']}일", '으로/로')
                speaker_c = rng.random() < 0.5
                topics.append(dict(heading=heading + '출하 일정', pnt=cust.format(**v) if speaker_c else pnt.format(**v),
                                   customer=pnt.format(**v) if speaker_c else cust.format(**v), owner=owner, due=due,
                                   note='확정' if state == '합의' and rng.random() < 0.3 else ''))
                truth.append(dict(item='출하 일정', item_aliases=['출하', '납기'], before=f"{v['mo']}월 {v['d']}일",
                                  after=f"{v['mo2']}월 {v['d2']}일", state=state, category='납기', topic=t))
                stats[state] += 1
                continue
            item, unit, values, category, aliases = rng.choice(free)
            used.add(item)
            a, b = pick_pair(rng, values)
            A, B = fmt(a, unit), fmt(b, unit)
            unit_in_note = rng.random() < 0.12
            show = (lambda x: x) if not unit_in_note else (lambda x: x.split(' ')[0] if ' ' in x else x)
            v = dict(i=item, a=show(A), b=show(B), bn=b)
            v.update(i_eul=josa(item, '을/를'), i_eun=josa(item, '은/는'), b_ro=josa(v['b'], '으로/로'),
                     bn_ro=josa(b, '으로/로'), a_ro=josa(v['a'], '으로/로'))
            if unit_in_note:
                note = f'단위 {unit}'
            if kind == 'keep':
                pnt, cust = rng.choice(KEEP)
            elif kind == 'measure':
                pnt, cust = rng.choice(MEASURE)
                v.update(m=fmt(a, unit), m_ro=josa(fmt(a, unit), '으로/로'), p=round(rng.uniform(88, 99), 1), h=rng.randint(2, 30), q=round(rng.uniform(0.1, 1.5), 2),
                         n=rng.randint(8, 30))
            else:
                pool = {'req': REQ, 'req_pnt': REQ_PNT, 'agree_x': AGREE_EXPLICIT, 'agree_i': AGREE_INDIRECT, 'hold': HOLD,
                        'withdraw': WITHDRAW, 'initial': INITIAL, 'initial_req': INITIAL_REQ}[kind]
                pnt, cust = rng.choice(pool)
                state = {'req': '요청', 'req_pnt': '요청', 'agree_x': '합의', 'agree_i': '합의', 'hold': '보류',
                         'withdraw': '철회', 'initial': '합의', 'initial_req': '요청'}[kind]
                if kind == 'hold' and rng.random() < 0.4:
                    note = '보류' if not note else note
                if kind == 'agree_x' and rng.random() < 0.4 and not note:
                    note = '확정'
                if kind == 'withdraw' and rng.random() < 0.3 and not note:
                    note = '철회'
                before = '' if kind in ('initial', 'initial_req') else A
                if not re.search(r'(?<![\d.±])' + re.escape(show(A)) + r'(?![\d.])', pnt.format(**v) + ' ' + cust.format(**v)):
                    before = ''                    # 원문에 없는 이전 값은 적지 않는다(지어내기 학습 방지)
                truth.append(dict(item=item, item_aliases=aliases, before=before, after=B, state=state, category=category, topic=t))
                stats[state] += 1
            if kind in ('keep', 'measure'):
                stats['nochange_topics'] += 1
            title_word = rng.choice([item, item + ' 협의', item + ' 건', '사양 협의', '공정 조건'])
            topics.append(dict(heading=heading + title_word, pnt=pnt.format(**v), customer=cust.format(**v),
                               owner=owner if kind not in ('keep', 'measure') else '', due=due if kind not in ('keep', 'measure') else '',
                               note=note))
        docs.append({'id': f'S{n + 1:03d}', 'project': project, 'equipment': equipment,
                     'date': f'2026-{mo:02d}-{dd:02d}', 'title': rng.choice(['정기 회의', '사양 협의', '공정 조건 협의', '시운전 회의', '검수 회의',
                                                                          f'{equipment} 회의']),
                     'topics': topics, 'truth': truth, 'optional': [], 'tags': ['시드'] + (['변경 없음'] if not truth else [])})
    meta = {'name': f'재학습 시드 v1 ({count}건)', 'documents': len(docs), 'truth_items': sum(len(d['truth']) for d in docs),
            'states': {k: stats[k] for k in ('요청', '합의', '보류', '철회')}, 'nochange_topics': stats['nochange_topics'],
            'no_change_documents': sum(not d['truth'] for d in docs), 'seed': seed,
            'note': '학습 전용. 모든 회사·프로젝트·수치는 가상. 평가 묶음·숨김 묶음을 보지 않고 만든 틀로 생성.'}
    return {'meta': meta, 'documents': docs}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--count', type=int, default=240)
    ap.add_argument('--seed', type=int, default=11)
    a = ap.parse_args()
    data = build(a.count, a.seed)
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(data['meta'], ensure_ascii=False))


if __name__ == '__main__':
    main()
