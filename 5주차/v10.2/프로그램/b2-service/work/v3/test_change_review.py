"""변경 검토(v8.2에서 옮김): 항목 낱말과 과거 조치 결과."""
from work.v3 import change_review as r, form_cases
from work.v3.test_form_cases import meeting

NAMES = ['CT-2701 [가상] 새온셀 양극 코터', '하람전지 전극 롤프레스 1호기']


def test_terms():
    assert r.wants('새온셀 양극 코터 립 갭 조정하면 어때?')
    assert r.terms('새온셀 양극 코터 립 갭 조정하면 어때?', NAMES) == ['립갭']
    assert r.terms('CT-2701 코팅 폭 1,300 mm로 바꿔도 될까?', NAMES) == ['코팅폭']
    assert r.terms('하람전지 압연 속도 올려도 될까?', NAMES) == ['압연', '속도']
    assert r.proposed('장력 150 N으로 낮추면 어때?') == '150 N'


def test_past_action_results():
    ms = [meeting('a', '2030-01-01', '1차 회의',
                  '1. 시운전',
                  '[pnt 품질팀] 권취 장력 편차 ±12 N 측정, 기준 ±8 N 초과 (담당 김하늘 · 비고 미달)',
                  '[pnt 설계팀] 대책: 댄서 롤 센서 영점 재조정 (담당 이도윤 · 비고 조치 중)'),
          meeting('b', '2030-01-08', '2차 회의',
                  '0. 지난 회의 후속사항',
                  '[pnt 품질팀] 센서 재조정 후 권취 장력 편차 ±11 N 측정, 기준 ±8 N 초과 (담당 김하늘 · 비고 미달)',
                  '[pnt 설계팀] 원인: 원인을 다시 검토한 결과 댄서 롤 베어링 마모로 판단 (담당 이도윤 · 비고 검토 중)',
                  '[pnt 설계팀] 대책: 댄서 롤 베어링 교체 (센서 영점 재조정으로 해결되지 않음) (담당 이도윤 · 비고 조치 중)'),
          meeting('c', '2030-01-15', '3차 회의',
                  '0. 지난 회의 후속사항',
                  '[pnt 품질팀] 베어링 교체 후 권취 장력 편차 ±5 N 측정, 기준 ±8 N 충족 (담당 김하늘 · 비고 완료)')]
    cases = form_cases.build(ms)
    acts = r.past_actions(cases, ['영점'], {'P': {'name': 'X'}})
    assert [a[1] for a in acts] == ['효과 없음']          # 괄호 안 이유('영점 재조정으로 해결되지 않음')는 조치로 세지 않는다
    assert r.past_actions(cases, ['베어링'], {'P': {'name': 'X'}})[0][1] == '해결'
