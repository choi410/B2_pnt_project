"""Conversational presentation of verified results, without another model call."""
import re


def present(result):
    mode=result.get('mode')
    if mode=='project_list' and result.get('answerable'):
        total=result.get('total_count',result.get('count',0)); shown=len(result.get('projects',[]))
        if ' 님이 PM을 ' in result.get('message',''):return result
        result['message']=f'등록된 프로젝트는 총 {total}개예요.' if shown==total else f'등록된 프로젝트 총 {total}개 중 {shown}개를 보여드릴게요.'
    elif mode=='project_owner':
        for p in result.get('points',[]):
            if p.get('text','').startswith('등록된 프로젝트 PM은 '):
                p['text']=p['text'].replace('등록된 프로젝트 PM은 ','PM은 ',1)
    elif mode=='meeting_lookup' and result.get('answerable') and '표시했습니다' in result.get('message',''):
        result['message']=f'조건에 맞는 회의록 {result.get("count",0)}건을 찾았어요.'
    return result


_NUMBER_GAP = re.compile(r'(20[0-9]{2})\s*년\s*([0-9]{1,2})\s*월\s*([0-9]{1,2})\s*일')
_UNIT_GAP = re.compile(
    r'(\d(?:[\d,.]*)\s*(?:m/min|mm/min|L/min|km/h|rpm|MPa|kPa|mm|cm|μm|µm|kW|kg|lx|℃|°C|%|N|m))'
    r'[ \t]+(으로|에서|부터|까지|보다|로|을|를|은|는|이|가|의|에|과|와|도|만)(?=$|[^가-힣])',
    re.IGNORECASE,
)
_CURRENT = re.compile(
    r'얼마|몇\s*(?:일|도|미터|밀리|[a-zA-Z℃%])|언제|어느\s*값|무슨\s*값|'
    r'뭐로|무엇으로|정했|합의했|합의됐|확정했|확정됐|결정했|결정됐|알려|보여'
)
_OTHER_PURPOSE = re.compile(
    r'왜|이유|원인|담당|책임|누가|비교|차이|논의|얘기|언급|원문|요약|전체|변경\s*(?:사항|이력|과정|흐름)|'
    r'이전|처음|최초|과거|실제|완료|작년|지난해|올해|지난달|기준일|\d{1,2}\s*월|'
    r'20\d{2}[-./]\d{1,2}|철회|취소|(?:안\s*건|항목|프로젝트)\s*(?:목록|별)|번역|영어|표로'
)
_REQUEST = re.compile(r'(?:요청|제안)(?:한|했(?:던|어|나요)?|된)\s*(?:값|수치|기준|조건|일)?|(?:요청|제안)\s*(?:값|수치)')


def polish(text):
    text = _NUMBER_GAP.sub(r'\1년 \2월 \3일', text)
    return _UNIT_GAP.sub(r'\1\2', text)


def date_label(date):
    return date.replace('-', '.')


def topic_key(title):
    return re.sub(r'[\s·_().-]', '', title).lower()


def revision_value(value):
    return '|'.join(re.findall(r'[0-9]+(?:[.,][0-9]+)*', value)) or re.sub(r'\s+', '', value).lower()


def answer_first(w, c, actor, question, context, result):
    """Attach a display summary and freeze the evidence it references."""
    if not result.get('answerable') or result.get('kind') != 'documents':
        return
    mode = result.get('mode')
    if mode in ('similar_cases', 'similar_case_outcome', 'similar_case_action'):
        similar_presentation(result, context)
        return
    if (mode not in (None, 'baseline', 'recorded_status', 'recorded_measurement', 'requested_value',
                     'recorded_schedule', 'project_mention', 'requested_change_value') or result.get('comparison_public')
            or context.get('meeting_ids') or context.get('input_scope', {}).get('meeting_id')):
        return
    query = context.get('query') or question
    if context.get('time_scope', {}).get('mode') not in (None, 'current') or _OTHER_PURPOSE.search(query):
        return
    requested = bool(_REQUEST.search(query))
    if not (requested or _CURRENT.search(query) or mode == 'baseline' and result.get('values')):
        return
    ids = context.get('project_ids') or list(dict.fromkeys(
        s['project_id'] for s in result.get('sources', []) if s.get('project_id')))
    if len(ids) != 1:
        return
    from work.v3.chat_tools import ReadTools
    from work.v3.meeting_review import review_pending
    from work.v3.question_policy import event_source, topic_matches

    reader = ReadTools(w, c, actor)
    project = reader.projects(ids)[0]
    pending = review_pending(w, c)
    events, meetings = reader.changes(ids)
    groups = {}
    for event in events:
        if event.get('review_state') == '확인됨' and event['meeting_id'] not in pending and event.get('title'):
            key = event.get('category'), topic_key(event['title'])
            groups.setdefault(key, []).append(event)
    subject = context.get('subject') or ''
    topics = [{'key': key, 'title': rows[0]['title']} for key, rows in groups.items()]
    matches = [topic for topic in topics if topic_key(topic['title']) == topic_key(subject)]
    if not matches:
        matches = topic_matches(topics, query, [project])
    if len(matches) != 1:
        return
    events = sorted(groups[matches[0]['key']], key=lambda e:(e.get('effective_date') or '', e.get('created_at') or ''))
    rows, proofs = [], {}
    current = latest_request = None
    last_value = None
    for event in events:
        value = event.get('after', '').strip()
        state = event.get('business_state')
        if not value or state not in ('확정', '요청', '보류', '철회'):
            return
        source = event_source(event, meetings[event['meeting_id']], project)
        date = meetings[event['meeting_id']].get('date') or event.get('effective_date') or ''
        if not source or not date:
            return
        state_label = ('최초 합의' if current is None else '합의') if state == '확정' else state
        mid = event['meeting_id']
        proof = proofs.get(mid)
        if proof is None:
            proof = {**source, 'id': f'P{len(proofs)+1}', 'exact_highlights': list(source['line_ids'])}
            proofs[mid] = proof
        else:
            proof['exact_highlights'] = list(dict.fromkeys(proof['exact_highlights'] + source['line_ids']))
            proof['line_ids'] = proof['exact_highlights']
        row = {'date':date, 'state':state_label, 'value':polish(value),
               'quote':source['text'], 'proof':proof['id']}
        rows.append(row)
        if state == '확정' and revision_value(value) != last_value:
            last_value, current = revision_value(value), row
        elif state == '요청':
            latest_request = row
    if requested:
        if not latest_request:
            return
        chosen = latest_request
        text = f"고객이 변경을 요청한 값은 {chosen['value']}입니다. ({date_label(chosen['date'])} 요청)"
    elif current:
        chosen = current
        text = f"현재 합의는 {chosen['value']}입니다. ({date_label(chosen['date'])} 합의)"
    else:
        chosen = rows[-1]
        tail = {'요청':'변경이 요청된 상태입니다.', '보류':'변경이 보류된 상태입니다.',
                '철회':'변경 요청이 철회됐습니다.'}[chosen['state']]
        text = f"아직 합의되지 않았습니다. {chosen['value']} {tail} ({date_label(chosen['date'])})"
        maintained = events[-1].get('before', '').strip()
        if maintained and any(maintained in sentence and '유지' in sentence and
                              not re.search(r'않|못|아니', sentence)
                              for sentence in re.split(r'[.!?]\s+|\n', chosen['quote'])):
            text += f" 원문에는 기존 {maintained} 유지가 기록돼 있습니다."
    visible = ' '.join(point.get('text', '') for point in result.get('points', []))
    original = [s for s in result.get('sources', []) if s.get('project_id') == project['id']]
    source_match = next(proof for proof in proofs.values() if proof['id'] == chosen['proof'])
    cited = any(s.get('meeting_id') == source_match['meeting_id'] and
                set(s.get('line_ids', [])) & set(source_match['line_ids']) for s in original)
    if not cited and not (original and topic_key(chosen['value']) in topic_key(visible)):
        return
    if current is not None:
        current['current'] = True
    result['answer_lead'] = {'type':'agreement', 'text':text, 'proof':chosen['proof'], 'rows':rows}
    result['answer_lead_sources'] = list(proofs.values())


def similar_presentation(result, context):
    mode = result.get('mode')
    case = (result.get('cases') or [None])[0] if mode == 'similar_cases' else context.get('similar_case')
    if not case:
        return
    proof = case.get('action_source_id' if mode == 'similar_case_action' else 'outcome_source_id')
    if not proof or not any(s['id'] == proof for s in result.get('sources', [])):
        return
    name = case['project_name']
    when = date_label(case['date'])
    if mode == 'similar_case_action':
        action = polish(result['points'][0]['text'])
        text = f"{name}의 당시 조치입니다. “{action}”"
    elif mode == 'similar_case_outcome':
        text = f"{name}에서 {case['outcome']}으로 합의했습니다. ({when})"
    else:
        action = polish(case['action']).rstrip('.。')
        # A short prefix ending in "후" already states what they did. Keep
        # the entire, original action available in the source panel.
        method = re.match(r'^([^.!?“”\n]{2,24}?)\s+후(?:에)?\s+', action)
        outcome = polish(case['outcome'])
        if method and outcome in action and not re.search(r'않|못|보류|예정', method[1]):
            text = f"{name}에서 {method[1]} 후 {outcome}으로 합의했습니다. ({when})"
        else:
            text = f"{name}에서 “{action}” · {outcome} 합의 ({when})"
    result['answer_lead'] = {'type':'similar', 'text':polish(text), 'proof':proof}
