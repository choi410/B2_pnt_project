from work.v3.analysis_checks import meeting_checks, uncited_change_lines

L = lambda *t: [{'id': f'L{i:03d}', 'text': x} for i, x in enumerate(t, 1)]


def test_uncited_change_line_is_flagged_but_kept_or_unchanged_lines_are_not():
    lines = L('1. 권취 장력', '[pnt] 권취 장력을 20 N에서 24 N으로 올리겠습니다.', '2. 롤 갭', '[pnt] 롤 갭은 120 ㎛ 그대로 유지합니다.',
              '3. 출하', '[고객사] 출하 일정 12/15', '4. 코팅 폭', '[고객사] 코팅 폭 800 → 780 mm 변경 요청')
    changes = [{'evidence': ['L008'], 'after': '780 mm'}]
    ids, total = uncited_change_lines(lines, changes)
    assert ids == ['L002'] and total == 1
    checks = meeting_checks(lines, changes, {'passes': [{'pipeline': 'joint'}]})
    assert [c['code'] for c in checks] == ['uncited_change']


def test_fallback_judge_error_and_several_values():
    lines = L('1. 클린도', '[pnt] 헤드 주변 Class 1,000, 그 외 Class 10,000')
    changes = [{'evidence': ['L002'], 'after': '헤드 주변 Class 1,000, 그 외 구역 Class 10,000'}]
    metrics = {'passes': [{'pipeline': 'validated-fallback', 'fallback_reason': '통합 분석 입력 한도를 넘었습니다.', 'state_judge_error': 'x'}]}
    codes = [c['code'] for c in meeting_checks(lines, changes, metrics)]
    assert codes == ['fallback', 'judge_error', 'several_values']
    assert meeting_checks(lines, [{'evidence': ['L002'], 'after': 'Class 1,000'}], {}) == []
