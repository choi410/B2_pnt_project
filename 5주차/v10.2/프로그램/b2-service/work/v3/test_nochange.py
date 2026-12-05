"""변경이 아닌 기록 걸러내기 시험. 사례는 헛짚음_dev_v1·easy·hard 측정에서 나온 가상 문장이다."""
from work.v3 import nochange


def _r(lines, title, before, after, state='요청'):
    refs = {f'L{i}': t for i, t in enumerate(lines)}
    return nochange.reason({'title': title, 'before': before, 'after': after, 'business_state': state,
                            'evidence': list(refs)}, refs)


def test_drops_kept_measured_schedule():
    assert _r(['레이저 출력 200 W는 현행대로 유지합니다.'], '레이저 출력', '', '200 W') == 'kept_value'
    assert _r(['박스 규격 400×300×200 mm 기존과 동일합니다.'], '박스 규격', '', '400×300×200 mm') == 'kept_value'
    assert _r(['검출 기준 100 ㎛ 유지.'], '검출 기준', '', '100 ㎛') == 'kept_value'
    assert _r(['25 m/min 기준으로 조립 진행 중입니다.', '속도는 지금이 딱 좋습니다. 25 유지해 주세요.'], '조립 속도', '', '25 m/min') == 'kept_value'
    assert _r(['버 높이 기준은 계약서대로 15 ㎛ 이하입니다. 변동 없습니다.'], '버 높이 기준', '', '15 ㎛ 이하') == 'kept_value'
    assert _r(['건조 온도 120℃에서 잔류 용제 210 ppm, 기준 300 ppm 이하 만족.', '좋습니다.'], '잔류 용제', '300 ppm', '210 ppm') == 'measured_value'
    assert _r(['풍량 측정값 42 ㎥/min, 설계값 40 ㎥/min 대비 정상.', '확인했습니다.'], '풍량', '40 ㎥/min', '42 ㎥/min') == 'measured_value'
    assert _r(['80 ㎛ 적용 완료. 과검 0.35%.'], '과검 비율', '', '0.35%') == 'measured_value'
    assert _r(['납기 9월 30일입니다.'], '납기', '', '9월 30일') == 'schedule'
    assert _r(['입회 검사는 11월 24일로 하겠습니다.'], '입회 검사 일정', '', '11월 24일') == 'schedule'


def test_keeps_real_changes():
    # 시험 결과 뒤에 적용을 정함, "그대로"가 합의 문장 안에 있음
    assert _r(['30분 균일도 시험 3회 모두 합격입니다.', '그럼 그대로 30분 적용합시다.'], '혼합 시간', '40분', '30분') is None
    assert _r(['4 m/min 시험 결과 건조 상태 이상 없었습니다.', '그럼 4로 적용해 주세요.'], '컨베이어 속도', '', '4 m/min') is None
    # 요청을 거두고 기존 값 유지 = 철회 기록
    assert _r(['±0.3 요청은 거두고 현 사양 ±0.5로 갑니다.'], '정밀도', '±0.5', '±0.3', '철회') is None
    # 요청, "N에서 M으로"
    assert _r(['혼합 시간을 40분에서 30분으로 줄여 달라고 하셨습니다.'], '혼합 시간', '40분', '30분') is None
    assert _r(['안전 펜스 높이를 1.8 m에서 2.0 m로 높여 달라는 요청입니다.'], '펜스 높이', '1.8 m', '2.0 m') is None
    # 날짜를 바꾸는 말이 있으면 남긴다
    assert _r(['납기를 9월 30일에서 10월 7일로 미뤄 주세요.'], '납기', '', '10월 7일') is None
    # 허용 범위 사양(hard H06·H16): 측정 숫자가 아니다
    assert _r(['편차 ±2.0%는 너무 넓습니다. ±1.5% 이내로 관리 가능합니까?'], '편차 허용 범위', '±2.0%', '±1.5%') is None
    assert _r(['견적 승인 났습니다. 말씀하신 대로 ±1.5로 가겠습니다. · 비고: 로딩량 편차, 기존 ±2.0 %'], '로딩량 편차', '±2.0 %', '±1.5') is None
    # 합의는 건드리지 않는다
    assert _r(['검출 기준 100 ㎛ 유지.'], '검출 기준', '', '100 ㎛', '합의') is None
    # 결과 숫자가 아닌 새 값(값이 근거에 없음)
    assert _r(['과검 0.2%입니다.'], '검출 기준', '100 ㎛', '80 ㎛') is None


def test_apply_reports_dropped():
    lines = [{'id': 'L1', 'text': '납기 9월 30일입니다.'}, {'id': 'L2', 'text': '속도를 30에서 35로 올려 주세요.'}]
    items = [{'title': '납기', 'before': '', 'after': '9월 30일', 'business_state': '요청', 'evidence': ['L1']},
             {'title': '속도', 'before': '30', 'after': '35', 'business_state': '요청', 'evidence': ['L2']}]
    kept, dropped = nochange.apply(items, lines)
    assert [x['title'] for x in kept] == ['속도'] and dropped[0]['reason'] == 'schedule'
