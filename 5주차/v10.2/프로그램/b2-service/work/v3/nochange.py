"""변경이 아닌 기록 걸러내기 (v10.2 헛짚음 줄이기). 규칙 기반, AI 호출 없음.

측정(헛짚음_dev_v1, easy, hard)에서 본 헛짚음은 대부분 세 가지였다.
  kept_value     : "200 W는 현행대로 유지", "기존과 동일", "변동 없습니다"처럼 그대로 둔다는 값.
  measured_value : "잔류 용제 210 ppm, 기준 300 ppm 이하 만족", "과검 0.35%"처럼 시험·측정 결과 숫자.
  schedule       : 이전 값 없이 날짜만 있는 일정("납기 9월 30일입니다").
근거 줄에 바꾸거나 요청·결정하는 말(변경·올려·요청·부탁·적용·확정·철회·승인·"N에서 M으로"·"M으로 가겠습니다"·"가능합니까" 등)이 하나라도 있으면 건드리지 않는다.
합의로 기록된 항목도 건드리지 않는다. 버린 항목은 metrics['nochange_dropped'] 에 남겨 확인할 수 있게 한다.
허용 범위(±) 값은 측정 숫자로 보지 않는다(hard H06·H16에서 편차 사양을 잘못 뺀 것을 고침).
끄기: B2_NOCHANGE=0
"""
import os
import re

VERSION = 'nochange-2'


def enabled():
    return os.environ.get('B2_NOCHANGE', '1') != '0'


# 바꾸지 않는다는 말·이미 끝난 일은 '바꾸는 말'로 세지 않도록 먼저 지운다.
_NEGATED = re.compile(r'(?:변경|변동|바뀐\s*것|바꿀\s*것)\s*(?:사항\s*)?(?:은|는|이|도)?\s*없\w*|바꾸지\s*않\w*|별도\s*변경\s*없이'
                      r'|(?:유지|그대로)\s*(?:해|하여|두어|둬)\s*주\w*|(?:적용|반영|설치|교체|진행)\s*(?:완료|후|했\w*|되었\w*|됐\w*|중)')
_CHANGE = re.compile(r'변경|바꾸|바꿔|바뀌|올려|올리|높이(?:고|겠|는|기로|면|자|려)|높여|낮추|낮춰|내리|내려|줄여|줄이|늘려|늘리|추가|증설|교체|요청|부탁|해\s*주|주세요'
                     r'|주셨으면|하시죠|합시다|갑시다|가시죠|가죠|동의|확정|수용|적용|진행|반영|철회|취소|거두|거둬|접겠|없던\s*걸로|→|->'
                     r'|에서\s*\S+\s*(?:으)?로|(?:으)?로\s*(?:가겠|갑시|갑니|가시|가죠|가자|하죠|합시)|대로\s*가|가능합니까|가능한지|가능할지|너무|승인|검토|보류|결정|정하|정해|원합니다|필요합니다|해야|가능할까|어떨까|제안')
_KEEP = re.compile(r'유지|그대로|동일|같습니다|같네요|같은|변동\s*없|변경\s*없|현행대로|바꾸지\s*않|기존과|사양대로|계약서대로|지난번\s*(?:합의|정한)|지난\s*회의와')
_MEASURE = re.compile(r'측정|시험|결과|합격|만족|정상|가동률|불량률|과검|검출률|평균|실적|기준\s*[\d.,]+\s*\S*\s*(?:이하|이내|이상|미만)')
_DATE_ONLY = re.compile(r'^\s*(?:\d{4}\s*[-./년]\s*)?\d{1,2}\s*(?:월|[-./])\s*\d{1,2}\s*일?\s*(?:까지|경|예정)?\s*$')
_N = re.compile(r'\d+(?:[.,]\d+)*')


def _num(text):
    m = _N.search(str(text or ''))
    return m and m.group(0).replace(',', '')


def _blank(text):
    return str(text or '').strip().lower() in ('', 'null', 'none', '-', '없음')


def reason(item, refs):
    if str(item.get('business_state') or '') == '합의':
        return None
    texts = [refs[r] for r in item.get('evidence') or [] if r in refs]
    if not texts:
        return None
    joined = ' / '.join(texts)
    if _CHANGE.search(_NEGATED.sub(' ', joined)):
        return None
    before, after = item.get('before'), item.get('after')
    if _blank(after):
        return None
    after_num = _num(after)
    if (_blank(before) or (after_num and _num(before) == after_num)) and _KEEP.search(joined):
        return 'kept_value'
    if after_num and '±' not in str(after) and _MEASURE.search(joined) and after_num in joined.replace(',', ''):
        return 'measured_value'
    if _blank(before) and _DATE_ONLY.match(str(after)):
        return 'schedule'
    return None


def apply(items, source_lines):
    """(남길 항목, 버린 항목 요약) 을 돌려준다."""
    refs = {x['id']: str(x.get('text') or '') for x in source_lines}
    kept, dropped = [], []
    for item in items:
        try:
            why = reason(item, refs)
        except Exception:
            why = None
        if why:
            dropped.append({'item': item.get('item') or item.get('title'), 'before': item.get('before'),
                            'after': item.get('after'), 'state': item.get('business_state'),
                            'evidence': item.get('evidence'), 'reason': why})
        else:
            kept.append(item)
    return kept, dropped
