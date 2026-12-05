"""상태 2단계 판단의 검증 규칙(모델 호출 없음)."""
import json
from work.v3.state_judge import verify, EXAMPLES

L = lambda *texts: [{'id': f'L{i}', 'text': t} for i, t in enumerate(texts, 1)]
AGREE = lambda a, v, val='': {'state': '합의', 'accept_line': a, 'value_line': v, 'accepted_value': val}


def test_examples_pool_is_consistent():
    for e in json.loads(EXAMPLES.read_text(encoding='utf-8'))['examples']:
        ok, why = verify(e['answer'], e['item'], [{'id': i, 'text': t} for i, t in e['lines']])
        assert ok == (e['answer']['state'] == '합의'), (e['kind'], why)


def test_withdrawn_request_is_not_agreement():
    b = L('[pnt] ±0.3은 납기 영향이 있습니다.', '[고객사] 납기를 지키는 쪽으로 결정했습니다. ±0.3 요청은 거두고 현 사양 ±0.5로 갑니다.')
    assert verify(AGREE('L2', 'L2', '±0.5'), {'after': '±0.5'}, b) == (False, 'guarded_accept')


def test_several_values_in_one_cell_are_not_promoted():
    b = L('[pnt] 헤드 주변만 Class 1,000을 맞추는 대안을 드립니다.', '[고객사] 대안으로 가시죠. 그 외 구역은 Class 10,000 그대로 두고요.')
    assert verify(AGREE('L2', 'L1'), {'after': '헤드 주변만 Class 1,000, 그 외 구역 Class 10,000'}, b) == (False, 'several_values')


def test_indirect_agreement_still_promoted():
    b = L('[pnt] 22 N 조건으로 시험했고 텔레스코핑 없었습니다.', '[고객사] 그럼 22로 정하겠습니다.')
    assert verify(AGREE('L2', 'L1', '22 N'), {'after': '22 N'}, b) == (True, 'ok')


def test_pnt_commitment_above_customer_request_is_agreement():
    b = L('1. 건조 풍량', '[pnt] 팬 용량 내라 문제없습니다. 2,200 CMH로 반영하겠습니다.', '[고객사] 풍량을 좀 올려 주셨으면 합니다. 지금 1,800인데 2,200 정도요.')
    assert verify(AGREE('L2', 'L3', '2,200 CMH'), {'after': '2,200 CMH'}, b) == (True, 'ok')
    b = L('1. 권취 방향', '[pnt] 가이드 롤 위치 변경으로 가능합니다. 하권으로 반영하겠습니다.', '[고객사] 권취 방향을 상권에서 하권으로 바꿔 주세요.')
    assert verify(AGREE('L2', 'L3', '하권'), {'after': '하권'}, b) == (True, 'ok')
    # 고객이 아래에서 검토·회신을 말하면 합의가 아니다.
    b = L('1. 폭', '[pnt] 30 mm로 반영하겠습니다.', '[고객사] 30 mm는 검토 후 회신드리겠습니다.')
    assert verify(AGREE('L2', 'L3', '30'), {'after': '30 mm'}, b)[0] is False
    # pnt 혼자 '반영하겠습니다'(고객 줄 없음)는 여전히 순서 위반
    b = L('1. 폭', '[pnt] 30 mm로 반영하겠습니다.', '[pnt] 30 mm 도면 반영 예정입니다.')
    assert verify(AGREE('L2', 'L3', '30'), {'after': '30 mm'}, b)[0] is False


def test_past_approval_is_not_a_condition_but_must_do_is():
    b = L('1. 로딩량 편차', '[pnt] ±1.5 % 달성하려면 슬롯다이 교체가 필요합니다.', '[고객사] 견적 승인 났습니다. 말씀하신 대로 ±1.5로 가겠습니다.')
    assert verify(AGREE('L3', 'L2', '±1.5'), {'after': '±1.5 %'}, b) == (True, 'ok')
    b = L('1. 코팅 방식', '[고객사] 비용은 승인됐습니다. 일정은 3주 말고 2주 안으로 줄여 주셔야 최종 발주 가능합니다. 연속으로 결정합니다.')
    assert verify(AGREE('L2', 'L2', '연속'), {'after': '연속'}, b)[0] is False
    b = L('1. 단가', '[고객사] 견적 받아 보고 결정하겠습니다. 30으로 하죠.')
    assert verify(AGREE('L2', 'L2', '30'), {'after': '30'}, b)[0] is False


def test_polite_request_is_not_acceptance():
    b = L('1. 컨베이어 속도', '[pnt] 컨베이어 속도를 3 m/min에서 4 m/min으로 올려 달라는 요청 받았습니다.', '[고객사] 네 4로 부탁드립니다.')
    assert verify(AGREE('L3', 'L2', '4'), {'after': '4 m/min'}, b) == (False, 'request_wording')
    b = L('1. 컨베이어 속도', '[pnt] 4 m/min 시험 결과 이상 없었습니다.', '[고객사] 그럼 4로 적용해 주세요.')
    assert verify(AGREE('L3', 'L2', '4'), {'after': '4 m/min'}, b) == (True, 'ok')


def test_suggest_mode_keeps_state_and_promote_mode_changes_it(monkeypatch):
    from work.v3 import state_judge
    lines = L('1. 권취 텐션', '[pnt] 22 N 조건으로 시험했고 텔레스코핑 없었습니다.', '[고객사] 그럼 22로 정하겠습니다.')
    ask = lambda block, item, examples: AGREE('L3', 'L2', '22 N')
    item = lambda: {'title': '권취 텐션', 'before': '20 N', 'after': '22 N', 'business_state': '요청', 'evidence': ['L2']}
    monkeypatch.delenv('B2_STATE_JUDGE', raising=False)
    a = item(); n, m = state_judge.judge([a], lines, ask)
    assert a['business_state'] == '요청' and a['state_judge']['suggested'] and m['state_judge_suggested'] == 1
    from work.v3.review_tier import assess
    assert any(r['code'] == 'judge_suggests' for r in assess(a, lines, [])['reasons'])
    monkeypatch.setenv('B2_STATE_JUDGE', 'promote')
    b = item(); state_judge.judge([b], lines, ask)
    assert b['business_state'] == '확정' and b['evidence'] == ['L2', 'L3']
    monkeypatch.setenv('B2_STATE_JUDGE', '0')
    c = item(); assert state_judge.judge([c], lines, ask) == (0, {}) and 'state_judge' not in c
