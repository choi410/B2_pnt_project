"""브리핑 어시스턴트(2판)의 검증 규칙 테스트. 모델은 가짜로 바꿔 끼운다(실제 품질은 evaluate_onboarding.py).

pytest가 없으면: python -B -X utf8 work\\v3\\test_onboarding.py
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from work.v3 import onboarding  # noqa: E402

PROFILE = {'name': 'test', 'model': 'fake', 'budget': 9000}


def meeting(mid, date, *texts):
    head = ['프로젝트: 테스트 설비', f'회의명: {mid}', f'회의일: {date}', '참석 PNT : 문태경 PM', '작성 문태경 · 승인 김상훈']
    return {'id': mid, 'project_id': 'P', 'title': mid, 'date': date, 'created_at': date, 'revision': 1,
            'lines': [{'id': f'L{i:03d}', 'text': t} for i, t in enumerate(head + list(texts), 1)]}


M1 = meeting('1차', '2026-12-11', '1. 드럼·전원',
             '[협력사] 드럼 제작 리드타임 20주, 조기 발주 필요 (담당 엄기철 · 일정 12/24)',   # L007 할 일
             '[고객사] 동박 두께 6㎛ 기준 요구 (담당 표성우 · 비고 신규)',                    # L008 사양·값
             '[pnt] 티타늄 드럼 Ø2,700 적용 (담당 하승완 · 비고 신규)')                      # L009 사양·값
M2 = meeting('2차', '2027-01-08',
             '[고객사] 표면 산화 방지 위해 산세 설비 추가 요청 (담당 진아름 · 비고 신규)',      # L006 할 일
             '[pnt] 드럼 Ø2,700 유지 확정 (담당 하승완 · 비고 확정)')                        # L007 결과·확정
M3 = meeting('3차', '2027-05-10', '[pnt] 산세 설비 설치·연동 확인 (담당 하승완 · 비고 완료)')  # L006


class FakeModel:
    """프롬프트 종류에 따라 답을 정한다. 받은 요청을 기록한다."""
    def __init__(self, **answers):
        self.answers = answers
        self.calls = []

    def __call__(self, system, payload, schema, max_tokens):
        kind = {onboarding.CLASSIFY_PROMPT: 'classify', onboarding.LINK_PROMPT: 'link', onboarding.VERIFY_PROMPT: 'verify',
                onboarding.GROUP_PROMPT: 'group', onboarding.STORY_PROMPT: 'story'}[system]
        self.calls.append((kind, payload, schema))
        answer = self.answers.get(kind)
        return answer(payload) if callable(answer) else (answer if answer is not None else {})


def keyword_classify(payload):
    out = []
    for s in payload['sentences']:
        t = s['text']
        kind = ('할 일' if re.search(r'발주|추가 요청|적용 \(담당 기민서', t) else '결과·확정' if re.search(r'확정|완료', t)
                else '사양·값' if re.search(r'㎛|Ø|mm', t) else '안내·기타')
        out.append({'id': s['id'], 'type': kind})
    return {'labels': out}


def test_content_lines_skip_header_and_section_titles():
    texts = [x['text'] for x in onboarding.content_lines(M1)]
    assert not any(t.startswith(('프로젝트:', '회의명', '회의일', '참석', '작성')) for t in texts)
    assert '1. 드럼·전원' not in texts and len(texts) == 3


def test_classify_keeps_only_follow_up_types_and_reads_owner_and_due_from_the_form():
    model = FakeModel(classify=keyword_classify)
    items = onboarding.classify(M1, 0, model, PROFILE)
    assert [x['line'] for x in items] == ['L007']                       # 사양 값 두 줄은 빠진다
    assert items[0]['owner'] == '엄기철' and items[0]['due'] == '12/24'
    assert items[0]['subject'].startswith('드럼 제작 리드타임')
    schema = model.calls[0][2]['properties']['labels']['items']['properties']
    assert schema['id']['enum'] == ['L007', 'L008', 'L009'] and '사양·값' in schema['type']['enum']


def test_classify_ignores_unknown_ids_and_types():
    model = FakeModel(classify={'labels': [{'id': 'L099', 'type': '할 일'}, {'id': 'L007', 'type': '무엇'}, {'id': 'L008', 'type': '보류'}]})
    items = onboarding.classify(M1, 0, model, PROFILE)
    assert [(x['line'], x['kind']) for x in items] == [('L008', '보류')]


def two_step(link, verify):
    return FakeModel(classify=keyword_classify, link=link, verify=verify, group={'topics': []})


def test_verify_step_rejects_a_same_word_different_action_link():
    # 연결 단계가 "드럼 발주"를 "드럼 Ø2,700 유지 확정"과 잘못 이어도, 검증 단계가 같은 일이 아니라고 하면 버린다.
    def link(p):
        return {'links': [{'item': r['id'], 'lines': [s['id'] for s in p['sentences'] if '드럼' in s['text'] and '드럼' in r['text']]}
                          for r in p['items']]}

    def verify(p):
        return {'checks': [{'pair': x['pair'], 'same': '발주' in x['sentence'], 'outcome': '끝남', 'reason': ''} for x in p['pairs']]}
    state = onboarding.build_state([M1, M2], [], two_step(link, verify), PROFILE)
    drum = next(x for x in state['items'] if x['line'] == 'L007' and x['meeting_id'] == '1차')
    assert drum['links'] == []
    assert onboarding.status_at(drum, 1)[0] == '이후 언급 없음'


def test_link_and_verify_resolve_a_differently_worded_follow_up():
    def link(p):
        return {'links': [{'item': r['id'], 'lines': [s['id'] for s in p['sentences'] if '산세' in s['text'] and '산세' in r['text']]}
                          for r in p['items']]}

    def verify(p):
        return {'checks': [{'pair': x['pair'], 'same': True, 'outcome': '끝남', 'reason': '설치·연동 완료가 확인됐다.'} for x in p['pairs']]}
    state = onboarding.build_state([M1, M2, M3], [], two_step(link, verify), PROFILE)
    acid = next(x for x in state['items'] if x['meeting_id'] == '2차')
    assert onboarding.status_at(acid, 1)[0] == '진행 중'      # 2차 직후: 기준 회의에서 나온 항목
    status, links = onboarding.status_at(acid, 2)
    assert status == '해결됨' and links[0]['line'] == 'L006' and links[0]['reason']


def test_resolved_items_are_not_offered_again():
    def link(p):
        return {'links': [{'item': r['id'], 'lines': [p['sentences'][0]['id']]} for r in p['items']]}
    model = two_step(link, lambda p: {'checks': [{'pair': x['pair'], 'same': True, 'outcome': '끝남', 'reason': ''} for x in p['pairs']]})
    onboarding.build_state([M1, M2, M3], [], model, PROFILE)
    offered = [len(c[1]['items']) for c in model.calls if c[0] == 'link']
    assert offered == [1, 1]   # 1차 항목은 2차에서 끝나서 3차에는 2차 항목만 남는다


def test_reason_with_numbers_not_in_the_source_is_dropped():
    def link(p):
        return {'links': [{'item': r['id'], 'lines': [p['sentences'][0]['id']]} for r in p['items']]}
    model = two_step(link, lambda p: {'checks': [{'pair': x['pair'], 'same': True, 'outcome': '진행 중', 'reason': '99일 지연됐다.'} for x in p['pairs']]})
    state = onboarding.build_state([M2, M3], [], model, PROFILE)
    assert state['items'][0]['links'][0]['reason'] == ''


def test_topics_group_with_quotes_then_drop_a_story_with_invented_numbers():
    changes = [{'id': 'c1', 'meeting_id': 'm1', 'effective_date': '2027-01-08', 'title': '코팅 폭', 'before': '50kA', 'after': '60kA',
                'business_state': '확정', 'quotes': ['[pnt] 폭 확대로 정류기 50kA → 60kA 상향'], 'evidence': ['L015']},
               {'id': 'c2', 'meeting_id': 'm1', 'effective_date': '2027-01-08', 'title': '속도', 'before': '25m/min', 'after': '20m/min',
                'business_state': '확정', 'quotes': ['속도 25 → 20m/min 조정'], 'evidence': ['L016']}]
    model = FakeModel(group={'topics': [{'topic': '정류기 용량', 'records': ['R1']}, {'topic': '생산 속도', 'records': ['R2']}]},
                      story={'stories': [{'topic': 'T1', 'story': '50kA → 60kA 상향', 'why': '폭 확대'},
                                         {'topic': 'T2', 'story': '25 → 18m/min', 'why': ''}]})
    out = onboarding.topics(changes, model, PROFILE)
    assert [t['topic'] for t in out] == ['정류기 용량']
    sent = next(c[1] for c in model.calls if c[0] == 'group')['records'][0]
    assert '원문: [pnt] 폭 확대로 정류기' in sent       # 제목이 틀려도 원문을 보고 묶을 수 있게 보낸다


def test_small_budget_drops_quotes_before_dropping_records():
    rows = onboarding.record_rows([{'id': f'c{i}', 'effective_date': f'2027-01-{i:02d}', 'title': '항목', 'before': '1', 'after': '2',
                                    'business_state': '확정', 'quotes': ['원문 ' * 30]} for i in range(1, 41)])
    text, kept = onboarding.group_lines(rows, 2400)
    assert len(kept) == 40 and '원문' not in text[0]
    text, kept = onboarding.group_lines(rows, 9000)          # 큰 모델 한도에서는 원문을 붙인다
    assert '원문:' in text[0]


def test_priorities_are_computed_without_a_model():
    items = [{'id': 'a', 'date': '2026-12-11', 'due': '12/24', 'text': '드럼 조기 발주 필요', 'tracking': {'status': '이후 언급 없음'}},
             {'id': 'b', 'date': '2027-02-19', 'due': '미정', 'text': '정류기 전류 보정', 'tracking': {'status': '진행 중'}},
             {'id': 'c', 'date': '2027-02-19', 'due': '미정', 'text': '출하 일정', 'tracking': {'status': '해결됨'}}]
    picks = onboarding.priorities(items, '전장 설계', '2027-02-19')
    assert [p['item_id'] for p in picks] == ['a', 'b']
    assert '기한 12/24 지남' in picks[0]['reason'] and '역할 관련' in picks[1]['reason']


def test_overdue_reads_month_day_in_the_meeting_year_and_rolls_over():
    assert onboarding.overdue('12/24', '2026-12-11', '2027-01-08')
    assert not onboarding.overdue('01/22', '2027-01-08', '2027-01-20')
    assert onboarding.overdue('01/10', '2026-12-11', '2027-02-01')   # 12월 회의의 1월 기한은 다음 해


def test_view_shows_the_state_as_of_an_earlier_meeting_without_model_calls():
    def link(p):
        return {'links': [{'item': r['id'], 'lines': [s['id'] for s in p['sentences'] if '산세' in s['text'] and '산세' in r['text']]}
                          for r in p['items']]}
    model = two_step(link, lambda p: {'checks': [{'pair': x['pair'], 'same': True, 'outcome': '끝남', 'reason': ''} for x in p['pairs']]})
    state = onboarding.build_state([M1, M2, M3], [], model, PROFILE)
    calls = len(model.calls)
    project = {'id': 'P', 'name': '테스트 설비', 'pm': 'team1'}
    early = onboarding.view(state, '2차', '', project, [{'id': 'team1', 'name': '김양일'}], [M1, M2], [])
    late = onboarding.view(state, '3차', '', project, [{'id': 'team1', 'name': '김양일'}], [M1, M2, M3], [])
    status = lambda v, mid: next(x['tracking']['status'] for x in v['items'] if x['meeting_id'] == mid)
    assert status(early, '2차') == '진행 중' and status(late, '2차') == '해결됨'
    assert status(late, '1차') == '이후 언급 없음'
    assert early['facts']['pm'] == '김양일' and early['as_of'] == '2027-01-08'
    assert len(model.calls) == calls                       # 브리핑을 열 때는 모델을 부르지 않는다
    assert next(x for x in late['items'] if x['meeting_id'] == '1차')['rule_found'] is False


def test_build_state_fails_when_every_meeting_fails():
    def ask(*args):
        raise ValueError('AI 모델을 사용할 수 없습니다.')
    try:
        onboarding.build_state([M1, M2], [], ask, PROFILE)
    except ValueError as error:
        assert 'AI 모델' in str(error)
    else:
        raise AssertionError('빈 상태가 만들어졌습니다.')


def test_cache_skips_model_calls_for_unchanged_meetings():
    class Memory(dict):
        def get(self, key):
            return super().get(key)

        def set(self, key, value):
            self[key] = value
    cache = Memory()
    first = two_step(lambda p: {'links': []}, lambda p: {'checks': []})
    onboarding.build_state([M1, M2], [], first, PROFILE, cache)
    again = two_step(lambda p: {'links': []}, lambda p: {'checks': []})
    onboarding.build_state([M1, M2, M3], [], again, PROFILE, cache)
    assert [c[0] for c in again.calls] == ['link', 'classify']   # 새 3차 회의 몫만 부른다


def test_parse_json_strips_thinking_and_text_around_the_object():
    assert onboarding.parse_json('<think>음</think>결과: {"a": 1} 끝') == {'a': 1}


if __name__ == '__main__':
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_') and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn(); print('통과', name)
        except Exception as error:  # noqa: BLE001
            failed += 1; print('실패', name, repr(error))
    print(f'{len(tests) - failed}/{len(tests)} 통과')
    sys.exit(1 if failed else 0)
