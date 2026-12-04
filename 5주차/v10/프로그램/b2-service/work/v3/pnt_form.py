"""The company's fixed minutes form (미팅 회의록, fixed on 2026-11-25).

Layout of the one sheet:
  top block   Project / Description / Item / Date / 作成 / 承認 / Sheet No / Revision (label, value to its right)
  table head  구 분 | 회 의 내 용 | 담당자 | 일 정 | 비 고
  rows        1 회의일자, 2 회의장소, 3 회의참석 (고객사 / PNT / 협력사), 4 회의내용
  회의내용     headings ("* 개조 내용 :", "1. 코팅 폭·속도") and statement rows: who said it (고객사 / pnt /
              협력사) left of the text, then 담당자, 일정 and a 비고 word.

read() turns the sheet into the lines the analysis reads, one statement per line:
  [고객사] 코팅 폭 800mm → 780mm 변경 요청 (담당 김도윤 · 비고 변경)
apply_remarks() then sets each change record's state from the 비고 column, which the writer filled in by
hand: the model no longer has to guess what the form already says.

비고 words: 신규 / 변경 say what kind of statement it is; 유지 says nothing changed; the others are the
state. The service keeps four states, so each maps to one, and the form's own word is kept in
`form_state` for display:
  확정, 완료, 합격 -> 확정     검토 중, 조치 중, 미달 -> 요청     보류 -> 보류     철회 -> 철회
"""
import re

STATE = {'확정': '확정', '완료': '확정', '합격': '확정', '검토 중': '요청', '조치 중': '요청', '미달': '요청',
         '제외': '철회',   # 채택하지 않은 요청·검토안: 바뀐 것이 없으므로 철회와 같이 다루고 화면에는 '제외'를 남긴다
         '보류': '보류', '철회': '철회'}
KIND = ('신규', '변경', '유지')
PRESERVE_FREE_REMARKS = True
INDIRECT_AGREEMENT = True
_TOP = {'project': 'project', 'description': 'description', 'item': 'item', 'date': 'date', '作成': 'author',
        '承認': 'approver', 'sheetno': 'sheet', 'revision': 'revision'}
_tight = lambda v: re.sub(r'\s+', '', str(v or ''))
_REMARK = re.compile(r'비고 (' + '|'.join(list(STATE) + list(KIND)) + r')\)\s*$')
_TAIL = re.compile(r'\s*\((?:담당|일정|비고) [^()]*\)\s*$')
_SPEAKER = re.compile(r'^\s*\[[^\]]{1,12}\]\s*')
_AGREEMENT = re.compile(
    r'(?:합의|확정|결정|승인)(?:\s*(?:합니다|한다|함|했다|하였(?:다|습니다)|했습니다|'
    r'했음|됩(?:니다)|된다|되었(?:다|습니다)|됐다|됐습니다|됨|한\s*것으로\s*기록합니다))?\s*$'
)
_TENTATIVE = re.compile(r'미확정|아직|(?:검토|논의|승인|확정|합의|결정)\s*(?:후|예정|시|여부|전제)|'
                        r'(?:[가-힣]+(?:으면|다면|라면|하면|되면|치면|나면|보면|라야|맞으면)(?=[\s,]|$)|[가-힣]+는\s*경우|'
                        r'전제(?:로|로만)|조건(?:으로|으로만)|[가-힣]+(?:해야|아야|어야)\s|'
                        r'(?:마친|끝난|완료한|통과한|확인한|검증한)\s*(?:후|뒤|다음))|["“”\u0027‘’]')
_DISPOSITION_END = re.compile(r'(보류|철회|취소)\s*(?:하기로\s*(?:최종\s*)?'
                              r'(?:결정|합의|확정))?(?:합니다|한다|함|했다|했습니다|하였다|'
                              r'하였습니다|하며|하고|했음)\s*$')
_NOT_CONFIRMED = re.compile(r'보류|철회|취소|제외|채택하지\s*않|(?:확정|합의|결정|승인).{0,14}(?:않|못|아니)')
_REQUEST_END = re.compile(r'주(?:세요|십시오|시기\s*바랍니다)|바랍니다|부탁(?:드립니다|합니다)|'
                          r'좋겠습니다|요청합니다|제안합니다')
_SENTENCE_BREAK = re.compile(r'(?<!\d)[.!?]|[.!?](?!\d)|\n')
_CLAUSE_BREAK = re.compile(r'(?<!\d),|,(?!\d)|;')
_NEGOTIATION_CONDITION = re.compile(
    r'다만|단서|조건부|전제|확인\s*(?:후|한\s*다음)|(?:시험|검증|검토|승인|확인)\s*(?:후|뒤)|'
    r'(?:한|된|끝난|본|마친|하고)\s*(?:다음(?:에)?|뒤|후)|아니|어렵|대신|재논의|재검토')
_IMPLICIT_COMMITMENT = re.compile(
    r'그(?:렇게|걸로|대로|쪽으로|안으로)\s*(?:가시죠|하시죠|하죠|진행(?:해\s*주(?:세요|십시오)|\s*부탁(?:드립니다|합니다)))|'
    r'이의\s*없(?:습니다|음|다)|승인(?:이|은)?\s*(?:났|났음|났습니다|났어요)|'
    r'(?:가시죠|하시죠|진행하죠|진행합시다)\s*[.。!]?$')
_YES_REPLY = re.compile(r'^\s*(?:네|예|동의합니다|좋습니다|알겠습니다)\s*[.!。]?\s*$')
_OFFER = re.compile(r'요청|제안|가능할까요|(?:안|대안)을?\s*드(?:립니다|렸습니다)')
_NUMBER = re.compile(r'(?<![\d.])[±+-]?\d+(?:,\d{3})*(?:\.\d+)?(?![\d.])')


def _text(v):
    if hasattr(v, 'isoformat'):
        return v.isoformat()[:10]
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _remark(v):
    """A 비고 cell as one of the known words ('검토중' -> '검토 중'), else ''."""
    t = _tight(v)
    return next((w for w in list(STATE) + list(KIND) if _tight(w) == t), '')


def _head(rows):
    """(row index, {'content','owner','due','remark': column}) of the table head, or None."""
    for n, row in enumerate(rows[:30]):
        names = {_tight(v): c for c, v in row}
        if '회의내용' in names and '비고' in names and '담당자' in names:
            return n, {'content': names['회의내용'], 'owner': names['담당자'], 'due': names.get('일정'), 'remark': names['비고']}
    return None


def is_form(rows):
    return _head(rows) is not None


def read(rows):
    """rows: one list of (column number, value) per sheet row, empty cells left out.
    Returns {'source', 'title', 'project', 'meeting_date'}; None when the sheet is not this form."""
    found = _head(rows)
    if not found:
        return None
    head, col = found
    top = {}
    for row in rows[:head]:
        cells = sorted(row)
        for i, (_, v) in enumerate(cells):
            key = _TOP.get(_tight(v).casefold())
            if key and i + 1 < len(cells) and _tight(cells[i + 1][1]).casefold() not in _TOP:
                top.setdefault(key, _text(cells[i + 1][1]))
    project = ' '.join(x for x in (top.get('project'), top.get('description')) if x)
    lines = [f'프로젝트: {project}'] if project else []
    if top.get('item'):
        lines.append('회의명: ' + top['item'])
    signed = [f'{k} {top[f]}' for k, f in (('작성', 'author'), ('승인', 'approver'), ('Revision', 'revision')) if top.get(f)]
    block = ''; when = ''
    body = []
    for row in rows[head + 1:]:
        cells = dict(row)
        text = _text(cells[col['content']]) if cells.get(col['content']) not in (None, '') else ''
        raw_remark = cells.get(col['remark'])
        remark = _remark(raw_remark)
        labels = [_text(v) for c, v in sorted(row) if c < col['content'] and not isinstance(v, (int, float)) and _text(v)]
        label = labels[-1] if labels else ''
        if _tight(label) in ('회의일자', '회의장소', '회의참석', '회의내용'):
            block = _tight(label); label = ''
        free_remark = (_text(raw_remark) if PRESERVE_FREE_REMARKS and not remark
                       and raw_remark not in (None, '') else '')
        if not text and not (block == '회의내용' and free_remark):
            continue
        if block == '회의일자':
            when = when or text; lines.append('회의일: ' + text); continue
        if block == '회의장소':
            lines.append('회의장소: ' + text); continue
        if block == '회의참석':
            lines.append('참석 ' + text); continue
        tail = [f'{k} {_text(cells[c])}' for k, c in (('담당', col['owner']), ('일정', col['due'])) if c and cells.get(c) not in (None, '')]
        if remark:
            tail.append('비고 ' + remark)
        if free_remark:
            text = (text + ' · ' if text else '') + '비고: ' + free_remark
        if not label and not tail and text.startswith('(') and body and body[-1][0].startswith('['):
            body[-1][0] += ' ' + text   # a reason written under a statement belongs to that statement
            continue
        body.append([(f'[{label}] ' if label else '') + text, tail])
    body = [text + (' (' + ' · '.join(tail) + ')' if tail else '') for text, tail in body]
    if signed:
        lines.append(' · '.join(signed))
    date = top.get('date') or ''
    m = re.search(r'(20\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})', date or when)
    return {'source': '\n'.join(lines + body), 'title': top.get('item', ''), 'project': project,
            'meeting_date': f'{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}' if m else ''}


def _plain(value):
    """A value the model copied as a whole line, without the form's speaker tag and tail."""
    return _TAIL.sub('', _SPEAKER.sub('', str(value))).strip()


_MEASURE = r'[±+\-]?\d+(?:[.,]\d+)*\s*(?:N\s*[·⋅.]\s*m|[A-Za-zµμ°℃%]+(?:/[A-Za-z]+)*|[개대초분])'
_MODE = r'(?:[가-힣A-Za-z][\w-]*\s+){1,4}방식'
_VALUE = rf'(?:{_MEASURE}|{_MODE}|20\d{{2}}-\d{{2}}-\d{{2}})'
_PAIR = re.compile(rf'(?P<old>{_VALUE})\s*에서\s*(?P<new>{_VALUE})\s*(?:으로|로)\s*(?:변경|전환|조정|수정|바꾸|바꿔|상향|하향|높이|높여|낮추|낮춰|늘리|늘려|줄이|줄여)')
_CHANGE_VERB = r'(?:변경|조정|전환|증액|감액|상향|하향|수정)'
_DISPOSITION = re.compile(rf'(?P<prefix>[^.!?]*?)\s*(?P<new>{_VALUE})\s*(?:으로|로)?\s*{_CHANGE_VERB}(?:\s*(?:요청|제안|건|안))?\s*(?:을|를|은|는|도)?\s*(?:[가-힣]+\s+){{0,5}}?(?P<state>보류|철회|취소)\s*(?:합니다|한다|했다|하였다|하고|하며|함)(?=[,.\s(]|$)')
_KEEP = re.compile(rf'(?:기존|현행|현재)\s+(?P<old>{_VALUE})\s*(?:을|를)?\s*(?:그대로\s*)?유지')
_NAMED_MODE_PAIR = re.compile(rf'^(?P<title>[^.!?]{{2,40}}?)(?:을|를|은|는)\s+(?:기존|현행|현재)\s+(?P<old>{_MODE})\s*에서\s*(?P<new>{_MODE})\s*(?:으로|로)\s*{_CHANGE_VERB}')


def explicit_disposition(text):
    """An affirmative disposition and a unique kept value in the same form row."""
    if not _SPEAKER.match(text) or not _TAIL.search(text):
        return None
    body = _plain(text)
    matches = list(_DISPOSITION.finditer(body))
    kept = list(_KEEP.finditer(body))
    if len(matches) != 1 or len(kept) != 1:
        return None
    match = matches[0]
    before, after = kept[0]['old'].strip(), match['new'].strip()
    prefix = match['prefix'].strip()
    # A categorical value can contain the subject before a possessive particle.
    if '의 ' in after:
        head, after = after.split('의 ', 1)
        prefix = (prefix + ' ' + head).strip()
    if _tight(before) == _tight(after):
        return None
    state = '보류' if match['state'] == '보류' else '철회'
    remark = _REMARK.search(text)
    if remark and STATE.get(remark[1], state) != state:
        return None
    return (re.sub(r'(?:을|를|의)\s*$', '', prefix).strip(), before, after, state)


def repair_values(items, source_lines, *, recover=False):
    """Separate explicit values without interpreting an unrelated number as a change."""
    refs = {line['id']: line['text'] for line in source_lines}
    dispositions = {ref: info for ref, text in refs.items() if (info := explicit_disposition(text))}
    covered = set()
    repaired = []
    for original in items:
        item = dict(original)
        evidence = item.get('evidence', ())
        matches = [(ref, dispositions[ref]) for ref in evidence if ref in dispositions]
        if len(matches) == 1:
            ref, (prefix, before, after, state) = matches[0]
            # Another change can share this row. Repair only a result that refers to its values.
            outputs = _tight(item['before'] + item['after'])
            if item['business_state'] == state or _tight(after) in outputs or _tight(before) in outputs:
                item.update(before=before, after=after, business_state=state)
                if prefix:
                    item['title'] = prefix
                covered.add(ref)
        else:
            for ref in evidence:
                row = refs.get(ref, '')
                if not _SPEAKER.match(row) or not _TAIL.search(row):
                    continue
                body = _plain(row)
                mode = _NAMED_MODE_PAIR.match(body)
                if mode and _tight(mode['new']) in _tight(item['after']):
                    item.update(title=mode['title'], before=mode['old'], after=mode['new'])
                    break
                pairs = list(_PAIR.finditer(body))
                if len(pairs) == 1 and _tight(pairs[0]['new']) in _tight(item['after']):
                    old, new = (pairs[0][k].strip() for k in ('old', 'new'))
                    title = re.sub(r'(?:을|를|은|는)\s*$', '', body[:pairs[0].start()].strip())
                    title = re.sub(r'\s+(?:기존|현행|현재)$', '', title).strip()
                    if title and ' ' in title:
                        item['title'] = title
                    item.update(before=old, after=new)
                    break
                # Existing modifier + component + object particle, followed by the new mode.
                label = re.match(r'^기존\s+(\S+)\s+(.{2,30}?)(?:을|를)\s+(.{2,30}?방식)(?:으로|로)\s*(?:바꿔|바꾸|변경|전환)', body)
                if label and not item['before'] and _tight(label[3]) in _tight(item['after']):
                    item.update(title=label[2].strip(), before=label[1]+' 방식', after=label[3])
                    break
        repaired.append(item)
    if recover:
        for ref, (prefix, before, after, state) in dispositions.items():
            if ref not in covered:
                repaired.append(dict(topic_id=None, title=prefix or after, category='미분류',
                                     before=before, after=after, business_state=state, evidence=[ref]))
    return repaired


def repair_disposition_titles(items, source_lines, earlier):
    """Use a unique earlier record of the same value pair for a row without a subject."""
    refs = {line['id']: explicit_disposition(line['text']) for line in source_lines}
    history = {}
    for old in earlier:
        pair = (_tight(old.get('before')), _tight(old.get('after')))
        if all(pair):
            key = (_tight(old['title']), old['category'])
            history.setdefault(pair, {})[key] = old
    for item in items:
        pair = (_tight(item['before']), _tight(item['after']))
        known = history.get(pair, {})
        if len(known) != 1:
            continue
        if any(refs.get(ref) and not refs[ref][0] for ref in item['evidence']):
            old = next(iter(known.values()))
            item.update(title=old['title'], category=old['category'])


def link_followup_fields(items, source_lines, members):
    """Use the fields from one cited form row for the work described in that row."""
    from work.v3.followups import iso

    refs = {line['id']: line['text'] for line in source_lines}
    covered = set()
    for original in items:
        title = original.get('description') or original.get('title') or ''
        if _TAIL.fullmatch(title):
            continue
        evidence = original.get('evidence', ())
        covered.update(evidence)
        if len(evidence) != 1:
            yield original
            continue
        row = refs.get(evidence[0], '')
        tail = _TAIL.search(row) if _SPEAKER.match(row) else None
        if not tail or not _plain(title) or _tight(_plain(title)) not in _tight(_plain(row)):
            yield original
            continue
        candidate = dict(original)
        for field in tail[0].strip()[1:-1].split(' · '):
            key, _, value = field.partition(' ')
            if key == '담당' and re.fullmatch(r'[가-힣]{2,4}', value) and value not in ('미지정','미확정'):
                candidate.update(owner_name=value, owner_id=members.get(value))
            if key == '일정' and re.fullmatch(r'20\d{2}[-./]\d{1,2}[-./]\d{1,2}', value):
                candidate['due'] = iso(value)
        if _REMARK.search(row) and _REMARK.search(row)[1] == '조치 중':
            candidate['kind'] = '확인사항'
        yield candidate
    # Both form fields and an explicit work action are needed to add a missing candidate.
    for ref, row in refs.items():
        tail = _TAIL.search(row) if _SPEAKER.match(row) else None
        if ref in covered or not tail:
            continue
        fields = dict(field.split(' ', 1) for field in tail[0].strip()[1:-1].split(' · ') if ' ' in field)
        name, due = fields.get('담당', ''), iso(fields.get('일정'))
        body = _plain(row)
        if (not due or not re.fullmatch(r'[가-힣]{2,4}', name) or name in ('미지정', '미확정', '담당자')
                or fields.get('비고', '') not in ('', '조치 중')
                or not re.search(r'(?:전달|공유|작성|제출|점검|실시|준비|제작|보완|발송|배포|게시|등록|재시험|정리)'
                                 r'\s*(?:합니다|한다|하기로\s*했다|할\s*예정입니다)\s*[.]?$', body)):
            continue
        yield dict(title=body, description=body, kind='업무', evidence=[ref],
                   owner_name=name, owner_id=members.get(name), start=None, due=due)


def _supports_confirmation(text, after, *, reply=False):
    """An affirmative commitment for this value, or a short direct approval in its thread."""
    body = _plain(text)
    remark = _REMARK.search(text)
    after = _tight(after)
    value = re.compile(r'(?<!\d)(?<!\d[.,])' + re.escape(after) + r'(?![.,]?\d)') if after else None
    # A structured confirmation cell is explicit, unless the statement contradicts it.
    if remark and remark[1] == '확정' and not _NOT_CONFIRMED.search(body):
        if not _REQUEST_END.search(body) and not _TENTATIVE.search(body):
            if value and value.search(_tight(body)):
                return True
            if reply and not re.search(_MEASURE, body) and re.fullmatch(r'(?:요청(?:안|한\s*내용)?\s*(?:대로)?\s*)?(?:승인|확정|동의)(?:합니다|함)?[.]?', body):
                return True
    for sentence in _SENTENCE_BREAK.split(body):
        # A condition in a leading clause also governs the commitment after a comma.
        if _TENTATIVE.search(sentence):
            continue
        for clause in _CLAUSE_BREAK.split(sentence):
            clause = clause.strip()
            agreement = _AGREEMENT.search(clause)
            if not agreement or _NOT_CONFIRMED.search(clause) or _REQUEST_END.search(clause):
                continue
            if value and value.search(_tight(clause)):
                return True
            if reply and agreement.start() == 0:
                return True
    return False


def _stated_disposition(text, after):
    """A decision to defer or withdraw the cited value is itself a disposition."""
    if not after:
        return None
    value = re.compile(r'(?<!\d)(?<!\d[.,])' + re.escape(_tight(after)) + r'(?![.,]?\d)')
    states = set()
    for sentence in _SENTENCE_BREAK.split(_plain(text)):
        if _TENTATIVE.search(sentence):
            continue
        for part in _CLAUSE_BREAK.split(sentence):
            match = _DISPOSITION_END.search(part)
            if match and value.search(_tight(part)):
                states.add('보류' if match[1] == '보류' else '철회')
    return next(iter(states)) if len(states) == 1 else None


def _speaker(text):
    """The party of a form statement: '[pnt 설계팀]' and '[pnt 품질·CS팀]' are both 'pnt'."""
    match = _SPEAKER.match(text)
    if not match:
        return ''
    label = match[0].strip().strip('[]').strip()
    return (label.split()[0] if label else '').casefold()


def _numeric_value(text):
    return [match.replace(',', '').lstrip('+') for match in _NUMBER.findall(text)]


def _indirect_agreement(order, texts, ids, item, remarks):
    """Require a value-bearing proposal and a nearby, unconditional answer by the other party."""
    after = _tight(item.get('after'))
    if not after or item.get('business_state') in ('보류', '철회'):
        return ()
    value = re.compile(r'(?<!\d)(?<!\d[.,])' + re.escape(after) + r'(?![.,]?\d)')
    numbers = _numeric_value(after)

    def same_value(text):
        if value.search(_tight(text)):
            return True
        values = _numeric_value(text)
        return bool(numbers and values and values[-1] == numbers[-1])

    guarded = lambda text: bool(_TENTATIVE.search(text) or _NOT_CONFIRMED.search(text)
                                or _NEGOTIATION_CONDITION.search(text))
    for pos, first_id in enumerate(order[:-1]):
        second_id = order[pos + 1]
        if first_id not in ids and second_id not in ids:
            continue
        first, second = texts[first_id], texts[second_id]
        speakers = {_speaker(first), _speaker(second)}
        if speakers != {'고객사', 'pnt'} or remarks[second_id] in KIND:
            continue
        proposal, reply = _plain(first), _plain(second)
        if guarded(proposal) or guarded(reply):
            continue
        if remarks[second_id] in STATE and STATE[remarks[second_id]] != '확정':
            continue
        proposal_text, _, _ = proposal.partition(' · 비고: ')
        reply_text, _, reply_remark = reply.partition(' · 비고: ')
        if not same_value(proposal) and not (re.search(r'비고(?:란|\s*칸)?', proposal_text) and same_value(reply_remark)):
            continue
        proposed = _REQUEST_END.search(proposal_text) or _IMPLICIT_COMMITMENT.search(proposal_text) or _OFFER.search(proposal_text)
        matching_replies = [sentence.strip() for sentence in _SENTENCE_BREAK.split(reply_text)
                            if _IMPLICIT_COMMITMENT.search(sentence)]
        acknowledgment = _YES_REPLY.fullmatch(reply_text)
        accepted = any(not _numeric_value(sentence) or same_value(sentence) for sentence in matching_replies)
        if not proposed or not accepted:
            # A bare acknowledgment of a request does not commit to it.
            if not acknowledgment or not _IMPLICIT_COMMITMENT.search(proposal_text):
                continue
        later = order[pos + 2:pos + 3]
        if any(_speaker(texts[i]) and remarks[i] not in KIND and guarded(_plain(texts[i])) for i in later):
            continue
        return first_id, second_id
    return ()


def apply_remarks(items, source_lines):
    """Set each record's state from the 비고 word of its lines. Lines without the form's tail are left
    to the model, so minutes in any other form pass through unchanged.

    - a state word on the record's own lines decides (the first one: '미달' before the '조치 중' reply);
    - 신규 / 변경 only: the reply that follows in the same block decides ('변경' then '[pnt] … 확정');
    - a change without explicit confirmation stays a request, including a blank remark;
    - 유지 only: nothing changed, the record is dropped.
    """
    remarks = {}
    for line in source_lines or []:
        m = _REMARK.search(str(line.get('text') or ''))
        remarks[line['id']] = m[1] if m else ''
    order = [line['id'] for line in source_lines]
    texts = {line['id']: str(line.get('text') or '') for line in source_lines}
    out = []
    for item in items:
        ids = sorted((i for i in item.get('evidence') or [] if i in remarks), key=order.index)
        own = [remarks[i] for i in ids if remarks[i]]
        if not ids or not any(is_statement(texts[i]) for i in ids):
            out.append(item); continue
        if own and all(r == '유지' for r in own):
            continue
        word = next((r for r in own if r in STATE), '')
        following = []
        if not word and any(r in ('신규', '변경') for r in own):
            for i in order[order.index(ids[-1]) + 1:]:
                if remarks[i] in KIND or not texts[i].startswith('['):
                    break   # the next statement of its own, or the next heading
                following.append(i)
                if remarks[i] in STATE:
                    word = remarks[i]; break
        confirmed = any(_supports_confirmation(texts[i], item.get('after')) for i in ids)
        confirmed |= any(_supports_confirmation(texts[i], item.get('after'), reply=True) for i in following)
        dispositions = {_stated_disposition(texts[i], item.get('after')) for i in ids + following} - {None}
        indirect = (_indirect_agreement(order, texts, ids, item, remarks)
                    if INDIRECT_AGREEMENT and not confirmed and not word and not dispositions else ())
        if indirect:
            item = {**item, 'evidence': [i for i in order if i in ids or i in indirect]}
            confirmed = True
        if len(dispositions) == 1:
            item = {**item, 'business_state': next(iter(dispositions))}
        elif dispositions:
            item = {**item, 'business_state': '요청'}
        elif word:
            state = STATE[word]
            # Inspection/completion labels retain their result marker, but do not set a new specification.
            if state == '확정' and not confirmed:
                state = item['business_state'] if item['business_state'] in ('보류', '철회') else '요청'
            item = {**item, 'business_state': state, 'form_state': word}
        elif item.get('business_state') not in ('보류', '철회'):
            item = {**item, 'business_state': '확정' if confirmed else '요청'}
        out.append({**item, **{k: _plain(item.get(k)) for k in ('title', 'before', 'after') if item.get(k)}})
    return out


RESULT = ('완료', '합격', '미달', '조치 중')   # inspection and action results: a record even without a number


def threads(source_lines):
    """The statements the 비고 column marks, grouped into one thread per subject:
    [{'ids': [line ids], 'section': the heading above}]. A thread opens at a marked statement (유지 is not
    one). Until it has a state, the lines under it are its replies ('변경' then '[pnt] … 확정'); an action
    reply ('조치 중') after a failed check ('미달') also belongs to it. Unmarked lines outside a thread and
    headings are not statements to record."""
    out = []; open_ = None; section = ''
    for line in source_lines or []:
        text = str(line.get('text') or '')
        if not text.startswith('['):
            section = text; open_ = None; continue
        m = _REMARK.search(text); word = m[1] if m else ''
        reply = open_ is not None and word not in KIND and (
            open_['state'] is None or (word == '조치 중' and open_['state'] == '미달'))
        if reply:
            open_['ids'].append(line['id'])
            if word in STATE and open_['state'] is None:
                open_['state'] = word
        elif word and word != '유지':
            open_ = {'ids': [line['id']], 'section': section, 'state': word if word in STATE else None}
            out.append(open_)
        else:
            open_ = None
    return [{'ids': t['ids'], 'section': t['section']} for t in out]


def uncovered(items, source_lines):
    """Threads none of whose lines a record cites."""
    cited = {i for x in items for i in x.get('evidence') or []}
    return [t for t in threads(source_lines) if not cited & set(t['ids'])]


_ANY_TAIL = re.compile(r'\s*\(((?:담당|일정|비고) [^()]*)\)')
_PARTY = r'(?:고객사|협력사|pnt|PNT|Pnt)(?:\s+[^\]\s][^\]]{0,10})?'   # '[pnt 설계팀]', '[고객사 공정기술팀]', '[협력사 정밀다이텍]'
_ANY_SPEAKER = re.compile(r'(^|(?<=[.\s]))\[' + _PARTY + r'\]\s*')


def plain_text(text):
    """Form statements as the service shows them: nothing is removed. Statements joined into one text
    ('[고객사] … (담당 한소희 · 비고 합격) [고객사] … (담당 …)') are put on separate lines, and a form statement
    ends with a line break so that statements joined later by the screen stay one per line.
    Text without the form's marks is returned as is."""
    text = str(text or '')
    if not _ANY_TAIL.search(text) and not _ANY_SPEAKER.search(text):
        return text
    text = re.sub(r'(\((?:담당|일정|비고) [^()]*\))[ \t]+(?=\S)', r'\1\n', text.strip())   # after a statement's tail
    text = re.sub(r'(?<=\S)[ \t]+(?=\[' + _PARTY + r'\] )', '\n', text)        # before the next speaker
    return text + '\n'


_NOTE_KIND = {'확정': '결정', '완료': '결정', '합격': '결정', '보류': '결정', '철회': '결정', '제외': '결정',
              '검토 중': '추가 확인', '조치 중': '추가 확인', '미달': '추가 확인'}


def split_notes(items, source_lines):
    """The model often answers a kickoff with one '결정' note that cites every statement. In the company form
    each statement is its own line with its own 비고, so a note that cites form statements becomes one note
    per line, and the 비고 decides its kind:
      확정 · 완료 · 합격 · 보류 · 철회 -> 결정      검토 중 · 조치 중 · 미달 -> 추가 확인
      신규 · 변경 with no reply yet -> 논의          유지 -> 논의
      no 비고 but a due date (일정) -> 후속 조치     otherwise the model's own kind
    A 신규 / 변경 line takes the state of the reply under it (see threads). Notes on other lines pass through."""
    texts = {x['id']: str(x.get('text') or '') for x in source_lines or []}
    own = {}
    for i, t in texts.items():
        m = _REMARK.search(t)
        own[i] = m[1] if m else ''
    if not any(own.values()):
        return items
    order = list(texts)
    state = dict(own)
    for i in order:
        if own[i] not in ('신규', '변경'):
            continue
        for j in order[order.index(i) + 1:]:
            if own[j] in STATE:
                state[i] = own[j]; break
            if own[j] in KIND or not texts[j].startswith('['):
                break
    out = []; seen = set()
    for item in items:
        if not (isinstance(item, list) and len(item) == 2 and isinstance(item[1], list)
                and any(isinstance(i, str) and texts.get(i, '').startswith('[') for i in item[1])):
            out.append(item); continue
        kind, ids = item
        for i in ids:
            if i in seen or not isinstance(i, str) or i not in texts:
                continue
            seen.add(i)
            line_kind = _NOTE_KIND.get(state[i]) or ('논의' if own[i] in KIND else None)
            if line_kind is None and '일정 ' in (_ANY_TAIL.search(texts[i]) or [''])[0]:
                line_kind = '후속 조치'
            out.append([line_kind or kind, [i]])
    return out


def is_statement(text):
    """A line of the company form with its speaker tag or its (담당 · 일정 · 비고) tail."""
    text = str(text or '')
    return bool(_ANY_TAIL.search(text) or _ANY_SPEAKER.search(text))
