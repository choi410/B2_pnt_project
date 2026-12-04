"""이전 값·새 값 보정 (v10.2 목표 2-3). 규칙 기반, AI 호출 없음. 근거 줄에 적힌 값만 쓴다.

오류 유형별 규칙 (측정에서 본 사례):
  explicit_pair : 근거에 "N에서 M으로"·"N → M" 이 있고 M이 새 값이면 이전 값은 N이다.
                  다른 줄의 다른 숫자(시험값 등)를 이전 값으로 쓴 경우를 바로잡는다.
  kept_swapped  : 철회·보류인데 새 값이 '유지·그대로·기존'으로 적힌 값이면 앞뒤가 바뀐 것이다(요청값이 새 값).
  word_after    : 철회·보류의 새 값 칸이 '보류'·'null'·빈칸·문장이면, 근거에서 요청값(새 값)과 유지값(이전 값)을 찾는다.
값을 하나로 정할 수 없으면 손대지 않는다. 고친 항목에는 item['value_fix'] = [규칙 이름] 을 남긴다.
"""
import os
import re

VERSION = 'value-fix-1'


def enabled():
    return os.environ.get('B2_VALUE_FIX', '1') != '0'
_N = r'[-+±Φφ]?\d+(?:[.,]\d+)*'
_UNIT = r'\s*(?:[A-Za-z%℃°㎛μ/³²]+|초|분|시간|일|주|개월|조|인치|만\s*m|도|t)?'
_PAIR = re.compile(rf'({_N})({_UNIT})\s*(?:에서|→|->|⇒)\s*({_N})({_UNIT})')
_KEPT = re.compile(rf'(?:기존|현행|현재)\s*({_N})|({_N}){_UNIT}\s*(?:은|는|를|을|으로|로)?\s*(?:그대로|유지)')
_DATE = re.compile(r'\d{4}\s*[-./년]\s*\d{1,2}|\d{1,2}\s*월\s*\d{1,2}\s*일|\d{1,2}/\d{1,2}')
_WORDISH = re.compile(r'^(?:|null|none|보류|철회|취소|미정|없음|-)$', re.I)


def _num(text):
    m = re.search(_N, str(text or ''))
    return m and re.sub(r'[,Φφ+]', '', m.group(0)).lstrip('±') or None


def _nums(text):
    return [re.sub(r'[,Φφ+]', '', x).lstrip('±') for x in re.findall(_N, str(text or ''))]


def _same(a, b):
    try:
        return a is not None and b is not None and abs(float(a) - float(b)) < 1e-9
    except ValueError:
        return a == b


def _unit(text):
    m = re.search(rf'{_N}\s*([^\d\s,.][^\s,.)]*)', str(text or ''))
    return m.group(1) if m else ''


def _with_unit(value, unit, like):
    """'35' + 단위 → like('38 N') 와 같은 모양('35 N')."""
    value = value.strip()
    if unit.strip():
        return value + (' ' if ' ' in str(like) else '') + unit.strip() if not value.endswith(unit.strip()) else value
    u = _unit(like)
    return f'{value} {u}' if u and ' ' in str(like) else (value + u if u else value)


def _sentence_like(after):
    return len(str(after)) > 25 and not _nums(after)[:1] == [str(after).strip()]


def fix(item, refs):
    texts = [refs[r] for r in item.get('evidence') or [] if r in refs]
    # 날짜·일정은 숫자 쪼개기로 다루지 않는다(기존 날짜 규칙이 따로 있다).
    if not texts or _DATE.search(str(item.get('after') or '') + ' ' + str(item.get('before') or '')):
        return item
    joined = ' / '.join(texts)
    state = item.get('business_state')
    before, after = str(item.get('before') or ''), str(item.get('after') or '')
    applied = []
    pairs = [(m.group(1), m.group(2), m.group(3), m.group(4)) for t in texts for m in _PAIR.finditer(t)]
    kept = [re.sub(r'[,Φφ+]', '', a or b).lstrip('±') for t in texts for a, b in _KEPT.findall(t)]

    # 철회·보류의 새 값 칸이 단어·문장: 근거의 쌍 또는 (유지값, 다른 값)으로 채운다.
    if state in ('보류', '철회') and (_WORDISH.match(after.strip()) or _sentence_like(after) and len(pairs) == 1):
        if len(pairs) == 1:
            x, xu, y, yu = pairs[0]
            before, after = _with_unit(x, xu or yu, x + (yu or xu)), _with_unit(y, yu or xu, y + (yu or xu))
            applied.append('word_after')
        else:
            keep = kept[0] if len(set(kept)) == 1 else (_num(before) if _num(before) else None)
            unit = _unit(before) or _unit(joined)
            others = [n for n in dict.fromkeys(_nums(joined)) if not _same(n, keep)]
            same_unit = [n for n in others if re.search(rf'{re.escape(n)}\s*{re.escape(unit)}', joined.replace(',', ''))] if unit else others
            if keep and len(same_unit) == 1:
                before, after = _with_unit(keep, unit, before or same_unit[0] + ' ' + unit), _with_unit(same_unit[0], unit, before or same_unit[0] + ' ' + unit)
                applied.append('word_after')
    # 철회·보류인데 새 값이 '유지'된 값이면 앞뒤가 바뀐 것이다.
    elif state in ('보류', '철회') and _num(after) and _num(before) and any(_same(k, _num(after)) for k in kept) \
            and not any(_same(k, _num(before)) for k in kept):
        before, after = after, before
        applied.append('kept_swapped')
    # 근거에 "N에서 M으로"가 있고 M이 새 값이면 이전 값은 N이다.
    if _num(after) and not applied:
        hit = [(x, xu, yu) for x, xu, y, yu in pairs if _same(re.sub(r'[,Φφ+]', '', y).lstrip('±'), _num(after))]
        if len({re.sub(r'[,Φφ+]', '', h[0]).lstrip('±') for h in hit}) == 1:
            x, xu, yu = hit[0]
            if not _same(re.sub(r'[,Φφ+]', '', x).lstrip('±'), _num(before)) and not _same(re.sub(r'[,Φφ+]', '', x).lstrip('±'), _num(after)):
                before = _with_unit(x, xu or yu, after)
                applied.append('explicit_pair')
    if applied:
        item = {**item, 'before': before, 'after': after, 'value_fix': applied}
    return item


def apply(items, source_lines):
    refs = {x['id']: str(x.get('text') or '') for x in source_lines}
    out = []
    for item in items:
        try:
            out.append(fix(item, refs))
        except Exception:
            out.append(item)
    return out
