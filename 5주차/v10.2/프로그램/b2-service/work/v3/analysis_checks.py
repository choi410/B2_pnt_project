"""회의록 단위 '확인 필요' 표시 (v10.2 목표 3). 규칙 기반, AI 호출 없음.

분석이 통째로 실패하면 이미 '분석 실패'로 보인다. 여기서는 조용히 틀릴 수 있는 경우를 잡는다.
  fallback       : 통합 분석이 형식 검사에서 떨어져 예비 방식으로 분석했다(긴 회의록, 응답 형식 오류 등).
  judge_error    : 상태 2단계 판단이 실패해 1차 상태만 남았다.
  uncited_change : 숫자와 변경 표현(→, A에서 B로, 변경·상향 등)이 있는데 어느 변경 기록의 근거에도 없는 줄. 놓친 변경일 수 있다.
  several_values : 한 항목의 새 값 칸에 값이 둘 이상 들어 있다(한 칸에 여러 안건).
  form_layout    : 양식 칸을 읽으며 남긴 경고(양식 행 위치가 다른 Excel 등).
결과는 meeting['checks'] = [{'code','text','lines'}]. 아무것도 막지 않는다.
"""
import re

VERSION = 'checks-1'
_NUM = re.compile(r'\d+(?:[.,]\d+)*')
_CUE = re.compile(r'→|->|⇒|에서\s*[-+±]?\d[\d.,]*\s*\S{0,6}\s*(?:으로|로)\b|(?:으로|로)\s*(?:변경|상향|하향|올리|내리|늘리|줄이|조정|바꾸)|'
                  r'변경|상향|하향|증가|감소|늘리|줄이|올려|내려|조정')
_NOT_CHANGE = re.compile(r'유지|그대로|동일|변경\s*없|변동\s*없|이상\s*없')
_DATEISH = re.compile(r'^\s*\d{1,2}\s*/\s*\d{1,2}\s*$|^\s*20\d{2}[-./]\d{1,2}[-./]\d{1,2}\s*$')


def _changes_cover(changes, lines, pad=1):
    order = [x['id'] for x in lines]
    covered = set()
    for e in changes:
        for ref in e.get('evidence') or []:
            if ref in order:
                k = order.index(ref)
                covered.update(order[max(0, k - pad):k + pad + 1])
    return covered


def uncited_change_lines(lines, changes, limit=5):
    covered = _changes_cover(changes, lines)
    out = []
    for x in lines:
        text = str(x.get('text') or '')
        if x['id'] in covered or _DATEISH.match(text) or len(text) < 6:
            continue
        nums = _NUM.findall(text)
        if not nums or not _CUE.search(text) or _NOT_CHANGE.search(text):
            continue
        out.append(x['id'])
    return out[:limit], len(out)


def several_values(changes):
    hits = []
    for e in changes:
        after = str(e.get('after') or '')
        parts = re.split(r'[,/;·](?!\d)|\s그\s*외|\s및\s', after)
        if sum(bool(_NUM.search(p)) for p in parts) > 1:
            hits.append(e)
    return hits


def meeting_checks(lines, changes, metrics=None, warnings=()):
    metrics = metrics or {}
    out = []
    passes = metrics.get('passes') or [metrics]
    if any((p or {}).get('pipeline') == 'validated-fallback' for p in passes):
        reason = next(((p or {}).get('fallback_reason') for p in passes if (p or {}).get('fallback_reason')), '')
        out.append({'code': 'fallback', 'lines': [],
                    'text': '통합 분석이 검사를 통과하지 못해 예비 방식으로 분석했습니다. 변경 항목이 빠졌을 수 있습니다.'
                            + (f' ({reason[:60]})' if reason else '')})
    if any((p or {}).get('state_judge_error') for p in passes):
        out.append({'code': 'judge_error', 'lines': [], 'text': '상태 2단계 판단이 실패해 1차 상태만 남았습니다. 합의 여부를 확인해 주세요.'})
    ids, total = uncited_change_lines(lines, changes)
    if ids:
        out.append({'code': 'uncited_change', 'lines': ids,
                    'text': f'숫자와 변경 표현이 있는데 변경 기록에 들어가지 않은 줄이 {total}개 있습니다. 놓친 변경인지 확인해 주세요.'})
    multi = several_values(changes)
    if multi:
        out.append({'code': 'several_values', 'lines': sorted({r for e in multi for r in e.get('evidence') or []}),
                    'text': f'새 값 칸에 값이 둘 이상인 항목이 {len(multi)}개 있습니다. 안건별로 나눠야 하는지 확인해 주세요.'})
    layout = [w for w in warnings or () if re.search(r'양식|행|칸|열', str(w)) and 'Excel 셀의 텍스트를 분석' not in str(w)]
    if layout:
        out.append({'code': 'form_layout', 'lines': [], 'text': ' / '.join(map(str, layout))[:200]})
    return out
