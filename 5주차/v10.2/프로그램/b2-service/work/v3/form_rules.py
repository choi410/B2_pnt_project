"""규칙 점검 (2026-12-02): 모델이 뽑은 변경 기록 중 회의록 양식 칸이나 원문에 없는 값을 걸러낸다.

1. 양식 칸을 변경으로 착각한 기록: 문장 끝 (담당 · 일정 · 비고) 칸은 판독기가 따로 읽는다.
   '○○ 담당자', '○○ 비고' 같은 이름이거나, 바뀐 값이 그 문장의 담당자 이름뿐인 기록은 버린다.
2. 원문에 없는 값: 바뀐 값(after)의 숫자·날짜가 회의록 어디에도 없으면 모델이 지어낸 것이다. 버린다.
   (이전 값 before는 앞선 회의에서 올 수 있어 검사하지 않는다.)
"""
import re

_FIELD_TITLE = re.compile(r'(?:담당자|담당|비고)\s*$')
_OWNER = re.compile(r'\((?:[^()]*?)담당\s+([가-힣]{2,4})')
_RESULT_WORD = re.compile(r'^(?:합격|미달|완료|확정|조치\s*중|검토\s*중|불합격)$')


def _numbers(text):
    return {x.lstrip('0') or '0' for x in re.findall(r'\d+(?:[.,]\d+)*', text or '')}


def clean(items, source_lines):
    """(남긴 기록, 버린 기록과 이유) 를 돌려준다."""
    texts = {line['id']: str(line.get('text') or '') for line in source_lines or []}
    everything = ' '.join(texts.values())
    stated = _numbers(everything)
    kept, dropped = [], []
    for item in items:
        title = str(item.get('title') or '').strip()
        after = str(item.get('after') or '').strip()
        cited = ' '.join(texts.get(i, '') for i in item.get('evidence') or [])
        owners = set(_OWNER.findall(cited))
        reason = ''
        if _FIELD_TITLE.search(title):
            reason = '양식 칸(담당·비고)을 변경으로 착각'
        elif after in owners or (re.fullmatch(r'[가-힣]{2,4}', after) and after in everything and re.search(r'담당', title)):
            reason = '바뀐 값이 담당자 이름'
        elif _RESULT_WORD.match(after) and re.search(r'비고|담당', title):
            reason = '양식 칸(담당·비고)을 변경으로 착각'
        else:
            missing = _numbers(after) - stated
            if missing:
                reason = '원문에 없는 값: ' + ', '.join(sorted(missing))
        if reason:
            dropped.append({'title': title, 'after': after, 'reason': reason})
        else:
            kept.append(item)
    return kept, dropped
