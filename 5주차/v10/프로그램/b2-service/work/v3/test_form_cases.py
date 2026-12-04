"""form_cases: 양식 규칙만으로 문제 → 원인 → 조치 → 결과를 묶는다(프로젝트 내용과 무관)."""
from work.v3 import form_cases


def meeting(mid, date, title, *texts):
    return {'id': mid, 'project_id': 'P', 'date': date, 'title': title,
            'lines': [{'id': f'L{i+1:03d}', 'text': t} for i, t in enumerate(texts)]}


MINUTES = [
    meeting('m1', '2030-01-05', '3차 회의 (사내 시운전 점검)',
            '1. 시운전',
            '[pnt 품질팀] 권취 장력 편차 ±12 N 측정, 기준 ±8 N 초과 (속도 60 m/min) (담당 김하늘 · 비고 미달)',
            '[pnt 설계팀] 원인: 댄서 롤 센서 영점 틀어짐으로 판단 (담당 이도윤 · 비고 검토 중)',
            '[pnt 설계팀] 대책: 댄서 롤 센서 영점 재조정 (담당 이도윤 · 일정 2030.01.08 · 비고 조치 중)',
            '[pnt 구매팀] 예비 센서 2개 구매 진행 (담당 박서진 · 일정 2030.01.20)'),
    meeting('m2', '2030-01-12', '4차 회의 (주간 공정 회의)',
            '0. 지난 회의 후속사항',
            '[pnt 설계팀] 댄서 롤 센서 영점 재조정 완료 (담당 이도윤 · 비고 완료)',
            '[pnt 품질팀] 권취 장력 편차 ±5 N 측정, 기준 ±8 N 충족 (속도 60 m/min) (담당 김하늘 · 비고 완료)',
            '[pnt 구매팀] 예비 센서 2개 구매 진행 중 (담당 박서진 · 일정 2030.01.20)'),
]


def test_case_chain_from_form_only():
    cases = form_cases.build(MINUTES)
    assert len(cases) == 1
    roles = [s['role'] for s in cases[0]['steps']]
    assert roles[:3] == ['문제', '원인', '조치']
    assert roles[-1] == '결과' and cases[0]['resolved']
    assert '±5 N' in cases[0]['steps'][-1]['text']
    # 시험 조건 괄호(속도 60 m/min)나 관계없는 구매 문장은 붙지 않는다.
    assert not any('예비 센서' in s['text'] for s in cases[0]['steps'])


def test_match_by_subject_words():
    cases = form_cases.build(MINUTES)
    assert form_cases.match(cases, '권취 장력이 들쭉날쭉한데 예전에 어떻게 했어?')
    assert not form_cases.match(cases, '건조로 온도가 높아')
