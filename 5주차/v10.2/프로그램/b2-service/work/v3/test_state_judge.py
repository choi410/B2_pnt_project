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
