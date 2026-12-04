"""원인 추적 대화: 재료 마스터의 확인 질문으로 원인을 좁힌다 (모델 없음)."""
from work.v3 import cause_trace as ct


def turn(question, previous=None):
    answer = ct.respond(None, None, None, question, {'job': {'result': previous}} if previous else None)
    return answer[1] if answer else None


def test_ambiguous_symptom_asks_which_one_then_narrows():
    r = turn('로딩 편차가 기준을 넘어. 원인이 뭘까?')
    assert r['trace']['pending'] == 'problem' and len(r['options']) == 2
    r = turn('폭 방향 로딩 편차', r)
    assert '확인 1' in r['message'] and r['options'] == ['예', '아니오', '모르겠어요']
    r = turn('아니요', r)
    assert '아닐 가능성' in r['message'] and '확인 2' in r['message']
    r = turn('예', r)
    assert '심(shim)' in r['message'] and '효과가 없었어요' in r['message'] and not r['trace']['pending']


def test_numeric_answer():
    r = turn('기재 파단이 자꾸 나는데 어떻게 해야 해?')
    r = turn('180 N이었어', r)
    assert '장력 과다' in r['message']


def test_other_questions_pass_through():
    assert turn('예전에 로딩 편차 어떻게 해결했어?') is None          # 과거 사례가 맡는다
    assert turn('하람전지 압연 속도 합의값 알려줘') is None
    r = turn('건조로 온도 편차가 커. 원인 좁혀줘')
    assert turn('그럼 FAT 일정은 언제야? 고객사 회신 일정도 알려줘', r) is None   # 답이 아니면 추적을 끝낸다
