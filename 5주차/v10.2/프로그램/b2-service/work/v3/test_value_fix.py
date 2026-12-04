"""이전 값·새 값 보정: 측정에서 본 오류 사례(가상 회의록)."""
from work.v3.value_fix import fix


def run(before, after, state, *texts):
    refs = {f'L{i}': t for i, t in enumerate(texts, 1)}
    out = fix({'title': 'x', 'before': before, 'after': after, 'business_state': state, 'evidence': list(refs)}, refs)
    return out['before'], out['after'], out.get('value_fix')


def test_explicit_pair_sets_previous_value():
    # H17: 시험값 42가 아니라 "35에서 38로"의 35가 이전 값
    assert run('42 N', '38 N', '확정', '[pnt] 42 N에서 끝단 터짐 3건 발생했습니다. 38 N에서는 0건입니다.',
               '(고객 답변 후) 네, 35에서 38로 변경 반영하겠습니다.')[:2] == ('35 N', '38 N')
    # H03: 이전 값이 비었을 때
    assert run('', '95 m/min', '요청', '[pnt] 선압은 현행 유지하고 속도만 80에서 95로 올리는 안을 드립니다.')[:2] == ('80 m/min', '95 m/min')


def test_withdrawn_or_held_values_swapped_back():
    # H04: "58 → 56 변경은 없던 걸로 ... 58 그대로"
    assert run('56', '58', '철회', '[고객사] 지난달 말씀드린 58 → 56 변경은 내부 사정으로 없던 걸로 하겠습니다. 58 그대로 가겠습니다.')[:2] == ('58', '56')
    # H28: "55 건은 없던 일로 하고 50으로 유지"
    assert run('55', '50', '철회', '[고객사] 예산 승인이 안 났습니다. 55 건은 없던 일로 하고 50으로 유지합니다.')[:2] == ('50', '55')


def test_word_or_sentence_in_new_value_filled_from_evidence():
    # P30·P50·P51: 새 값 칸에 '보류'
    assert run('36 °', '보류', '보류', '[pnt] 분사 각도 43 ° 적용 건은 작업 순서를 다시 검토해야 합니다. 일단 보류하고 기존 36 °는 그대로 유지합니다.')[:2] == ('36 °', '43 °')
    assert run('382 mm', '보류', '보류', '[pnt] 권취 직경 427 mm 적용 건은 작업 순서를 다시 검토해야 합니다. 일단 보류하고 기존 382 mm는 그대로 유지합니다.')[:2] == ('382 mm', '427 mm')
    # P13: 철회인데 새 값 null, 요청값 14가 이전 값 칸에
    assert run('14 mm', 'null', '철회', '[고객사] 절단 깊이 14 mm 적용을 요청했으나 현장 기준과 맞지 않아 철회합니다. 기존 12 mm를 그대로 유지합니다.')[:2] == ('12 mm', '14 mm')
    # P05: 새 값 칸에 문장
    b, a, _ = run('', '가압 시간을 16 초에서 22 초로 조정하는 안은 반복 시험 자료가 부족해 보류하기로 결정했습니다.', '보류',
                  '[pnt] 가압 시간을 16 초에서 22 초로 조정하는 안은 반복 시험 자료가 부족해 보류하기로 결정했습니다.')
    assert (b, a) == ('16 초', '22 초')


def test_correct_items_are_left_alone():
    assert run('20 N', '22 N', '요청', '[고객사] 권취 장력을 20 N에서 22 N으로 올려 주세요.')[2] is None
    assert run('50', '55', '철회', '[고객사] 55 건은 없던 일로 하고 50으로 유지합니다.')[2] is None
    assert run('', '6인치', '확정', '[pnt] 권취 코어는 6인치로 확정합니다.')[2] is None
    # 날짜는 건드리지 않는다
    assert run('', '2027-01-08', '확정', '창고 보관 후 2027년 1월 8일 납품으로 조정하겠습니다.')[2] is None
    assert run('', '2027-01-08', '확정', '납품일 2026-12-18 → 2027-01-08 변경')[2] is None
    # 음수 온도
    assert run('', '-45 ℃', '확정', '[고객사] 제습기 온도 -40 → -45 ℃ 확정합니다.')[:2] == ('-40 ℃', '-45 ℃')
