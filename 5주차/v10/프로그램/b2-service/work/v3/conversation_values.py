"""Compare referenced record values without treating prior AI prose as evidence.

History supplies accessible project/field identities and date scopes only.
Every value is reread through the source-verified agreement policy. Unsupported
operations, missing evidence and ambiguous targets stop before broad generation.
"""
import re
from datetime import date
from decimal import Decimal
from fastapi import HTTPException
from work.v3.chat_tools import ReadTools
from work.v3 import question_policy as policy
from work.v3.answer_meaning import COMPLETION_ACTIONS, completion_answer
from work.v3.query_intent import compact, strip_labels, ATTRIBUTE
from work.v3.question_scope import describe_scope, plan_question, DATE
from work.v3.topic_search import source_for
from work.v17.evidence_text import MEASUREMENT_TERM, NUMBER, UNIT, measurement_key, measurement_matches
from work.v17.retrieval import document_lines


DELIVERY = r'(?:(?:(?:신규|후속|기존)\s+)?(?:장비|설비)\s*)?(?:납품\s*일(?:자)?|납기(?:일(?:자)?)?)'
DELIVERY_FIELD = re.compile(rf'\s*(?:[-•]\s*)?{DELIVERY}(?=$|\s|[이가은는을를의:])')
DELIVERY_MENTION = re.compile(DELIVERY)
ACCEPTANCE_STATUS = re.compile(
    r'(?:(?:그럼|그러면)\s*)?(?P<test>SAT|FAT)(?:은|는|이|가|도)?\s*'
    r'(?:(?:이미|아직)\s*)?(?:끝났|했|완료\s*(?:됐|했|되었)|실시\s*(?:됐|했))'
    r'(?:어(?:요)?|나요|습니까|지)[?!.\s]*', re.I,
)
LATEST_DATE = re.compile(
    r'(?:(?:그럼|그러면)\s+)?(?:지금|현재|최종|최신)(?:은|는)?\s*(?:언제|며칠)(?:로)?\s*'
    r'(?:바뀌었|변경됐|변경되었|정해졌|확정됐|됐)(?:어(?:요)?|지|나요)[?!. ]*'
)
CHANGE_REASON = re.compile(
    rf'(?:(?:그렇게|그걸|그게|그건|그럼|그러면)\s+)?'
    rf'(?:(?:{DELIVERY}|(?:납품\s*)?일정)(?:이|가|은|는)?\s*)?'
    r'(?:(?:왜\s*(?:미뤘|미뤄졌|바뀌었|연기됐|연기했|변경됐))(?:어(?:요)?|나요|지)|'
    r'(?:미룬|바뀐|연기한|변경한|연기된)\s*(?:이유|사유)(?:는|가|은)?\s*(?:뭐야|뭐지|무엇인가요)?)[?!. ]*'
)
DATE_GAP = re.compile(
    rf'(?:(?:이랑|랑|하고|와|과|의|와의|과의)\s*)*'
    rf'(?:최종\s*)?{DELIVERY}(?:의|은|는)?\s*(?:차이|간격)(?:가|는|은)?\s*'
    r'(?:며칠|몇\s*일)(?:이야|이나|인가요|이지|이니|나)?[?!. ]*'
)
AGREEMENT = re.compile(r'(?:합의|확정|결정)(?:했다|하였다|됐|되었|함|됨)|정했다')
UNSETTLED = re.compile(
    r'요청|제안|가안|예정|검토|보류|미정|철회|취소|무효|하지\s*않|되지\s*않|못했'
)
REVOKED = re.compile(r'철회|취소|무효|기존.{0,10}(?:효력|합의).{0,8}보류')
DELIVERY_DATE_QUESTION = re.compile(r'언제\s*(?:납품|인도)되기로|(?:납품|인도)되기로.{0,12}언제')
ORIGINAL_DELIVERY = re.compile(r'원래|당초|처음')
DELAY_CAUSE_END = re.compile(r'(?:늦어(?:져|져서|서)?|지연(?:돼|되어|되어서|돼서))\s*[,，]?\s*$')
DELIVERY_DRAFT = re.compile(
    r'(?=.*(?:날짜|납기|납품일))(?=.*(?:사유|이유))'
    r'(?:(?:그럼|그러면)\s+)?(?:고객(?:사)?|거래처)(?:에게|한테|에)\s*'
    r'(?:보낼|전달할|안내할)\s*(?:[가-힣]+\s*){0,12}(?:문장|문구|안내문|초안)'
    r'(?:으로|로|을|를)?\s*(?:[가-힣]+\s*){0,12}(?:적어|써|작성해|만들어)\s*(?:줘(?:요)?|주세요)[?!. ]*'
)
ACTUAL_DELIVERY = re.compile(
    r'(?:(?:그럼|그러면|그렇다면)\s*)?(?:(?:장비|설비)(?:가|는|도)?\s*)?'
    r'(?:(?:이미|실제로?)\s*)?납품(?:이|을)?\s*(?:끝났|됐|되었|했|완료됐|완료되었)'
    r'(?:어(?:요)?|나요|지|다는\s*(?:뜻|거)(?:이야|야|예요))[?!. ]*'
)
CURRENT_AGREEMENT = re.compile(
    r'(?:(?:그럼|그러면)\s*)?(?:지금|현재|최종|최신)(?:은|는)?\s*'
    r'(?:결국\s*)?얼마(?:로)?\s*(?:정했|정해졌|확정했|확정됐|합의했|됐)(?:어(?:요)?|지|나요)[?!. ]*'
)
REQUEST_REASON = re.compile(
    rf'(?:(?:그럼|그러면)\s+)?(?P<value>{NUMBER})(?:\s*(?P<unit>{UNIT}))?\s*'
    r'(?:까지|로|으로)?\s*(?:올려|내려|바꿔|맞춰|높여|낮춰|조정해)\s*달라(?:고)?\s*'
    r'(?:한|했던|요청한)\s*(?:이유|사유)(?:가|는|은)?\s*(?:뭐였어|뭐야|뭐지|무엇인가요)?[?!. ]*', re.I
)
REQUEST_VALUE = re.compile(
    r'(?:(?:그럼|그러면)\s+)?(?:(?:고객(?:사)?|거래처)(?:가|이)\s*)?'
    r'(?:요청|제안)한\s*(?P<field>[가-힣][가-힣\s]{0,24}?)(?:은|는|이|가)?\s*'
    r'(?:얼마|언제|몇\s*(?:도|mm|cm|bar|m/min))(?:야|였어(?:요)?|지|였나요|인가요)[?!. ]*', re.I
)
VALUE_GAP = re.compile(r'(?:그)?(?:두|둘|2)(?:프로젝트|대상)?(?:중)?(?:어느|어떤)(?:쪽|프로젝트|값)(?:이|가)?'
                       r'(?:몇(?P<unit>도|mm|cm|bar|rpm|kpa|mmin))?(?P<order>높|낮)(?:아|아요|지|나요|은가요)')
RETURN_TO_REASON = re.compile(
    r'(?:아까|앞서|방금)\s*(?:프로젝트)?\s*(?:에서|은|는)?\s*왜\s*(?:그렇게|그걸로)\s*'
    r'(?:정했|결정했|합의했|정했다고\s*했)(?:어(?:요)?|지|나요)[?!. ]*'
)
TEST_AGREEMENT = re.compile(
    r'(?:그|해당)\s*(?:시험|테스트|실험)\s*(?:뒤에?|후에?|결과로)\s*'
    r'(?:정한|합의한|확정한|결정한)\s*(?P<field>[가-힣][가-힣\s]{0,25}?)(?:은|는|이|가)?\s*'
    r'(?:얼마였어|얼마야|몇\s*도였어|뭐였어|뭐야)[?!. ]*'
)
VALUE_PRESENTATION = 'record_value_presentation'
VALUE_RESTATEMENT = re.compile(
    r'(?:(?:방금|앞서)(?:\s*확인한)?|그)\s*(?:(?:합의된|확정된)\s*)?(?P<target>합의값|확정값|값|날짜|폭|온도|속도)'
    r'(?:만|를|을)?\s*(?:(?P<english>영어로)\s*)?'
    r'(?:(?:한\s*(?:줄|문장)(?:만|로|으로)?|짧게)\s*)?(?:적어|써|알려|말해|전달해)\s*(?:줘(?:요)?|주세요)[?!. ]*'
)
SHORT_ENGLISH_REPLY = re.compile(
    r'(?:영어로(?:\s*부탁(?:해요)?)?|in\s+english(?:\s*,?\s+please)?|english\s+please|'
    r'(?:(?:can|could|would)\s+you\s+)?(?:say|restate|explain|put)\s+(?:that|it)\s+in\s+english'
    r'(?:\s+in\s+one\s+sentence)?)[.!?\s]*', re.I
)
SCALAR_FOLLOWUP = re.compile(rf'(?:(?:그럼|그러면)\s+)?(?P<value>{NUMBER})(?:\s*(?P<unit>{UNIT}))?'
                             r'\s*(?:[?!]|(?:이야|맞아|맞지|인가요)\??)?', re.I)
ANSWER_SUMMARY = re.compile(
    r'(?:(?:방금|앞서?|위|이전|그)\s*(?:답변|답|내용|결과)(?:을|를)?\s*)?'
    r'(?:(?:간단히|짧게|핵심만)\s*)?(?:요약|정리)\s*해\s*(?:줘(?:요)?|주세요)[?!. ]*'
)


def presentation_sources(w, c, actor, result, source_ids):
    from work.v17.evidence_text import content_line

    refs = {source['id']:source for source in result.get('sources', [])}
    tools = ReadTools(w, c, actor)
    checked = []
    try:
        for sid in dict.fromkeys(source_ids):
            source = refs.get(sid)
            if not source or not source.get('fingerprint') or not source.get('line_ids'):
                return []
            line_ids = source.get('exact_highlights') or source['line_ids']
            doc = tools.original(source['meeting_id'], fingerprint=source['fingerprint'], line_ids=line_ids)
            if doc['project_id'] != source.get('project_id'):
                return []
            lines = [line for line in doc['lines'] if content_line(line['text'])]
            if not lines:
                return []
            checked.append((source, lines))
    except HTTPException:
        return []
    return checked


def summarize_previous(w, c, actor, question, result):
    """Keep the sentences that directly supported the prior answer."""
    claims = result.get('points', [])
    if not claims or any(not claim.get('sources') for claim in claims):
        return None
    source_ids = [sid for claim in claims for sid in claim['sources']]
    checked = presentation_sources(w, c, actor, result, source_ids)
    entries = {}
    for source, lines in checked:
        for line in lines:
            text = line['text'].strip()
            key = source['project_id'], text
            point = entries.setdefault(key, {'project_id':source['project_id'],
                'project_name':source['project_name'], 'text':text, 'sources':[]})
            if source['id'] not in point['sources']:
                point['sources'].append(source['id'])
    project_ids = list(dict.fromkeys(source['project_id'] for source, _ in checked))
    context = {'query':question, 'project_ids':project_ids,
               'project_id':project_ids[0] if len(project_ids)==1 else None}
    if not entries or len(entries)>8 or sum(len(text) for _, text in entries)>1600:
        text = ('원문 근거를 다시 확인할 수 없어요. 필요한 내용을 다시 조회해 주세요.' if not entries else
                '앞 답변의 근거가 여러 항목에 걸쳐 있어요. 요약할 항목을 지정해 주세요.')
        return context, {'kind':'clarification', 'mode':VALUE_PRESENTATION, 'answerable':False,
                         'message':text, 'points':[], 'sources':[]}
    sources = [{**source, 'exact_highlights':[line['id'] for line in lines]}
               for source, lines in checked]
    return context, {'kind':'documents', 'mode':VALUE_PRESENTATION, 'answerable':True,
                     'message':'앞 답변의 근거를 간단히 모았어요.', 'points':list(entries.values()), 'sources':sources}


ENGLISH_OUTPUT = re.compile(
    r'영어(?:로|\s*(?:한두|두|한|짧은)\s*문장으로)\s*(?:짧게\s*|간단히\s*)?(?:답|말|작성|설명)')
COMPLETION_CLAUSE = re.compile(
    rf'(?<![가-힣])(?P<work>(?:(?:장비|설비)\s+)?(?:{"|".join(COMPLETION_ACTIONS)}))'
    r'(?:[은는이가을를도])?\s*(?:실제로?\s*|이미\s*)?'
    r'(?:끝났|완료됐|완료되었|했|됐|되었)(?:는지(?:도)?|어(?:요)?|나요|습니까)(?=$|[^가-힣])')
STATUS_ENGLISH = {
    '교체':'replacement', '출고':'dispatch', '출하':'shipment', '납품':'delivery', '인도':'handover',
    '설치':'installation', '검수':'acceptance inspection', '검사':'inspection', '수령':'receipt',
    '접수':'registration', '제출':'submission', '반입':'move-in', '발송':'dispatch', '교정':'calibration',
    '개조':'modification', '보수':'repair', '입고':'intake',
}


def english_status(point):
    status = point.get('recorded_status', {})
    event = STATUS_ENGLISH.get(status.get('action'))
    if not event:
        return None
    return {
        'completed':f'The meeting notes record completion of the {event}.',
        'not_performed':f'The meeting notes say the {event} was not carried out.',
        'unverified':f'Completion of the {event} was not confirmed in the meeting notes.',
        'conflict':f'The meeting notes disagree on whether the {event} was completed.',
    }.get(status.get('state'))


def lookup_status_in_english(w, c, actor, question, previous, projects, project_id=None, meeting_id=None):
    """Honor a fresh status check before treating an English request as restatement."""
    if not ENGLISH_OUTPUT.search(question):
        return None
    queries = list(COMPLETION_CLAUSE.finditer(question))
    if len(queries) != 1:
        return None
    query = queries[0]
    prefix = question[:query.start()].strip(' ,')
    suffix = question[query.end():]
    if '는지' in query[0] and not re.search(r'확인|조회|찾',suffix):
        return None
    tools = ReadTools(w,c,actor)
    named = policy.name_matches(projects,prefix)
    previous_context = (previous or {}).get('context',{})
    same_project = re.search(r'(?:같은|그|이|해당)\s*프로젝트(?:에서|의)\s*$',prefix)
    format_prefix = re.fullmatch(r'영어로\s*(?:답하되|답해\s*줘)[,.\s]*',prefix)
    remaining_prefix = strip_labels(prefix,named)
    remaining_prefix = re.sub(r'영어로\s*(?:답하되|답해\s*줘)[,.\s]*','',remaining_prefix).strip(' ,')
    label_suffix = re.fullmatch(r'(?:프로젝트\s*)?(?:에서|의|은|는)?',remaining_prefix)
    if not same_project and prefix and not format_prefix and (not named or not label_suffix):
        return None
    if meeting_id:
        docs = tools.meetings(meeting_ids=[meeting_id])
        if project_id and project_id != docs[0]['project_id']:
            return None
        project_id = docs[0]['project_id']
        if named and project_id not in {p['id'] for p in named}:
            return None
    if project_id:
        if named and project_id not in {p['id'] for p in named}:
            return None
        selected = [p for p in projects if p['id']==project_id]
    elif named:
        selected = named
    elif same_project or format_prefix:
        selected = [p for p in projects if p['id']==previous_context.get('project_id')]
    else:
        selected = projects
    if len(selected)!=1:
        return None
    project = selected[0]
    docs = tools.meetings([project['id']],meeting_ids=[meeting_id] if meeting_id else None)
    scope = plan_question(question,docs)
    if scope['mode']=='clarify':
        return None
    if meeting_id:
        scope['meeting_ids']=[meeting_id]
    actual_query = query['work']+' 완료됐어?'
    result = completion_answer(w,c,selected,actual_query,scope)
    if result is None:
        return None
    for point in result['points']:
        message = english_status(point)
        if not message:
            return None
        point['text']=message
    result['message']='' if result['points'] else 'I could not find a meeting record that establishes the status of this work.'
    result['notice']='Based on the registered meeting notes. A plan or agreement alone does not establish completion.'
    result['notice'] += (' Meeting record range: '+str(scope.get('start') or 'earliest record')+
                         ' to '+str(scope.get('end') or 'latest record')+'.'
                         if scope.get('start') or scope.get('end') else '')
    return ({'query':actual_query,'subject':query['work'],'project_id':project['id'],
             'project_ids':[project['id']],'label':project['name'],'time_scope':scope,
             'meeting_ids':scope.get('meeting_ids',[])},result)


def present_previous_answer(w, c, actor, question, previous, project_id=None, meeting_id=None):
    """Reformat verified evidence without replacing the last lookup."""
    result = (previous or {}).get('job', {}).get('result', {})
    if result.get('kind') != 'documents' or not result.get('answerable'):
        return None
    if not (project_id or meeting_id) and ANSWER_SUMMARY.fullmatch(question):
        return summarize_previous(w, c, actor, question, result)
    match = VALUE_RESTATEMENT.fullmatch(question)
    from work.v3.chat_interpreter import ENGLISH_RESTATEMENT
    english = bool(match and match['english'] or ENGLISH_RESTATEMENT.fullmatch(question)
                   or SHORT_ENGLISH_REPLY.fullmatch(question))
    points = result.get('points',[])
    if english and result.get('mode')=='recorded_delivery_agreement' and not (project_id or meeting_id):
        value=result['values'][0]
        checked=presentation_sources(w,c,actor,result,value['sources'])
        if not checked:
            return None
        context={'query':question,'project_id':value['project_id'],'project_ids':[value['project_id']]}
        return context,{'kind':'documents','mode':VALUE_PRESENTATION,'answerable':True,'points':[],
                        'message':f"The meeting minutes record an agreed delivery date of {value['value']}, while the contract date remains unverified.",
                        'sources':[dict(s,exact_highlights=[line['id'] for line in lines]) for s,lines in checked]}
    if english and not match and result.get('mode')=='recorded_status' and len(points)==1:
        point = points[0]
        if message := english_status(point):
            checked = presentation_sources(w,c,actor,result,point.get('sources',[]))
            pid = point.get('project_id')
            if project_id and pid!=project_id or meeting_id and (
                    not checked or any(source['meeting_id']!=meeting_id for source,_ in checked)):
                return None
            context = {'query':question,'project_id':pid,'project_ids':[pid] if pid else []}
            if not checked or any(source['project_id']!=pid for source,_ in checked):
                return context, {'kind':'clarification','mode':VALUE_PRESENTATION,'answerable':False,
                                 'message':'I could not reverify the original source. Please run the lookup again.',
                                 'points':[],'sources':[]}
            return context, {'kind':'documents','mode':VALUE_PRESENTATION,'answerable':True,
                             'message':message,'points':[],'sources':[source for source,_ in checked]}
    if project_id or meeting_id:
        return None
    values = result.get('values', [])
    if (not (match or english) or result.get('mode') not in ('baseline','recorded_measurement')
            or len(values) != 1 or len(result.get('points', [])) != 1):
        return None
    value = values[0]
    text = value['value']
    target = match['target'] if match else ''
    title = value['title']
    if target in ('폭','온도','속도') and target not in title:
        return None
    is_date = bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', text))
    if (target == '날짜' and not is_date) or (not is_date and not MEASUREMENT_TERM.fullmatch(text)):
        return None
    if is_date:
        try:
            date.fromisoformat(text)
        except ValueError:
            return None
    project_id = value['project_id']
    checked = presentation_sources(w, c, actor, result, value.get('sources', []))
    if not checked or any(source['project_id'] != project_id for source, _ in checked):
        return None
    if not match and (len(checked) != 1 or len(checked[0][1]) != 1 or '이후 ' in result['points'][0]['text']):
        return None  # A bare language request must not drop later qualifications.
    if english:
        text = f'The agreed date is {text}.' if is_date else f'The agreed value is {text.replace("℃", "°C")}.'
    context = {'query':question, 'project_id':project_id, 'project_ids':[project_id]}
    sources = [] if match else [{**source, 'exact_highlights':[line['id'] for line in lines]} for source,lines in checked]
    return context, {'kind':'documents' if sources else 'conversation', 'mode':VALUE_PRESENTATION, 'answerable':True,
                     'message':text, 'points':[], 'sources':sources}


def scalar_followup(w, c, actor, question, previous, project_id=None, meeting_id=None):
    match = SCALAR_FOLLOWUP.fullmatch(question)
    if not match:
        return None
    prior = previous or {}
    result = prior.get('job', {}).get('result', {})
    values = result.get('values', [])
    clarify = _record_clarification(question, '어느 프로젝트의 어떤 항목을 확인할까요? 예: 압연 속도가 135인지 확인해 줘.')
    if prior.get('state') != 'done' or not result.get('answerable') or meeting_id:
        return clarify
    scope = prior.get('context', {}).get('time_scope', {})
    points = result.get('points', [])
    if len(points) != 1:
        return clarify
    point = points[0]
    pid = point.get('project_id')
    if not pid or project_id not in (None, pid):
        return clarify
    checked = presentation_sources(w, c, actor, result, point.get('sources', []))
    if not checked or any(s['project_id'] != pid for s, _ in checked):
        return clarify
    title = ''
    if result.get('mode') in ('baseline','recorded_measurement') and len(values) == 1 and values[0]['project_id'] == pid:
        title = values[0]['title']
        recorded = MEASUREMENT_TERM.fullmatch(values[0]['value'].strip())
        description = f'앞서 확인한 {title}의 합의값은'
    elif point.get('verification') == 'source_quote' and all(source.get('exact_highlights') for source, _ in checked):
        mentions = [m for _, lines in checked for line in lines for m in MEASUREMENT_TERM.finditer(line['text'])]
        recorded = mentions[0] if mentions and len(set(map(measurement_key, mentions))) == 1 else None
        description = '앞서 인용한 원문에 적힌 값은'
    else:
        return clarify
    if not recorded:
        return clarify
    amount, unit = measurement_key(match)
    expected, known_unit = measurement_key(recorded)
    sources = [{**source, 'exact_highlights':[line['id'] for line in lines]} for source, lines in checked]
    label = ' · '.join(filter(None, (sources[0]['project_name'], title)))
    message = f'{description} {recorded[0]}입니다.'
    if unit and unit != known_unit:
        message += ' 입력한 단위는 원문과 달라요.'
    elif amount == expected:
        message = '네. ' + message
    return {'query':question, 'project_id':pid, 'project_ids':[pid], 'subject':title,
            'time_scope':scope, 'label':label}, {
        'kind':'documents', 'mode':VALUE_PRESENTATION, 'answerable':True, 'message':message,
        'points':[], 'sources':sources, 'notice':describe_scope(scope) if scope else '',
    }


def delivery_snapshot(docs, *, earliest=False):
    from work.v3.change_queries import confirmed_delivery_pair
    from work.v3.answer_meaning import clauses

    rows, revoked = [], []
    for doc in docs:
        if not doc.get('date'):
            continue
        for line in document_lines(doc):
            for quote in clauses(line['text']):
                field = DELIVERY_FIELD.match(quote)
                if not field:
                    # A causal lead-in may come before a fully stated date change.
                    field = next((match for match in DELIVERY_MENTION.finditer(quote)
                                  if DELAY_CAUSE_END.search(quote[:match.start()])
                                  and confirmed_delivery_pair(quote[match.start():])), None)
                if not field:
                    continue
                if REVOKED.search(quote) and not re.search(r'요청.*(?:철회|취소)|(?:철회|취소).*검토',quote):
                    revoked.append(doc['date'])
                if not AGREEMENT.search(quote) or UNSETTLED.search(quote):
                    continue
                dates = list(DATE.finditer(quote[field.end():]))
                changed = len(dates)==2 and confirmed_delivery_pair(quote)
                if not (len(dates)==1 or changed):
                    continue
                m = dates[-1]
                try:
                    value = date(*(int(m[k]) for k in ('year','month','day')))
                except (TypeError,ValueError):
                    continue
                rows.append((doc,line,value,changed))
    choose_day = min if earliest else max
    day = choose_day((row[0]['date'] for row in rows),default='')
    selected = [row for row in rows if row[0]['date']==day]
    if not selected or len({row[2] for row in selected})!=1:
        return None
    if earliest:
        # A change records a preceding date, which need not be the first agreement.
        if any(row[3] for row in selected):return None
    elif any(d>=day for d in revoked):
        return None
    changed = [row for row in selected if row[3]]
    return min(changed or selected,key=lambda row:row[0]['meeting_id'])


def delivery_answer(w,c,actor,question,previous=None,project_id=None,meeting_id=None):
    """Resolve follow-ups about a cited delivery schedule from registered minutes."""
    from work.v17.questions import corpus
    from work.v3.conversation_context import cited_topic
    if not meeting_id and re.search(r'계약\s*상',question):
        reader=ReadTools(w,c,actor)
        named=policy.name_matches(reader.projects(),question)
        if len(named)==1 and project_id in (None,named[0]['id']):
            project=named[0]
            wording=strip_labels(question,[project]).strip()
            if re.fullmatch(r'(?:의\s*)?계약\s*상\s*(?:장비\s*)?납품일(?:은|이|을)?\s*'
                            r'(?:언제(?:야|인가요)?|알려\s*(?:줘(?:요)?|주세요))[?!.\s]*',wording):
                snapshot=delivery_snapshot(reader.meetings([project['id']]))
                if snapshot:
                    doc,line,value,_=snapshot
                    source=source_for(doc,project,'S1',[line])
                    source['exact_highlights']=source['line_ids']
                    day=value.isoformat()
                    return ({'query':question,'project_id':project['id'],'project_ids':[project['id']],
                             'label':project['name'],'subject':'장비 납품일'},
                            {'kind':'documents','mode':'recorded_delivery_agreement','answerable':True,
                             'message':f'회의록에서 납품일을 {day}로 합의한 기록을 찾았어요. 계약서 기준 납품일은 확인되지 않았어요.',
                             'points':[],'sources':[source],
                             'values':[{'project_id':project['id'],'title':'장비 납품일','value':day,
                                        'since':doc['date'],'sources':['S1']}]})
    from work.v3.content_query import CAUSAL_WORDING

    latest, reason = LATEST_DATE.fullmatch(question), CHANGE_REASON.fullmatch(question)
    draft, actual = DELIVERY_DRAFT.fullmatch(question), ACTUAL_DELIVERY.fullmatch(question)
    original = bool(ORIGINAL_DELIVERY.search(question) and DELIVERY_DATE_QUESTION.search(question)
                    and not re.search(r'왜|사유|이유|담당|가정|제외|비교|요청|제안|[\d]년',question)
                    and not DATE.search(question))
    if meeting_id or not (latest or reason or draft or actual or original or
                          re.search(r'납품\s*일|납기',question) and re.search(r'차이|간격',question)):
        return None
    prior = (previous or {}).get('context',{})
    available = [p for p in w.all_records(c,'project') if actor['id'] in p['members'] and not p.get('deleted_at')]
    named = policy.name_matches(available,question)
    gap = bool(named and DATE_GAP.fullmatch(strip_labels(question,named).strip()))
    if not (latest or reason or draft or actual or gap or original):
        return None
    if gap:
        projects = named if not project_id else [p for p in named if p['id']==project_id]
    elif original and len(named)==1 and project_id in (None,named[0]['id']):
        projects = named
    else:
        ids = prior.get('project_ids',[])
        if len(ids)!=1 or prior.get('meeting_ids') or (project_id and project_id!=ids[0]):
            return None
        projects = [p for p in available if p['id']==ids[0]]
    ids = [p['id'] for p in projects]
    if not ids:
        return None
    docs = corpus(w,c,ids)
    if not gap and not (original and projects==named):
        result = previous.get('job',{}).get('result',{})
        old_query = prior.get('subject') or prior.get('query','')
        if (not result.get('answerable')
                or not (re.search(DELIVERY,old_query) or DELIVERY_DATE_QUESTION.search(old_query))
                or not cited_topic('납품일',result,docs)):
            return None

    scope = {'mode':'current','start':None,'end':None}
    if (reason or draft or actual) and prior.get('time_scope',{}).get('mode') in ('as_of','period','on_date'):
        from work.v3.question_scope import in_scope
        scope=prior['time_scope']
        docs=[doc for doc in docs if in_scope(doc,scope)]
    context = {'query':question,'project_ids':ids,'project_id':ids[0] if len(ids)==1 else None,
               'subject':'납품일','time_scope':scope,'meeting_ids':[],'record_followup':True,
               'label':projects[0]['name']+' · 납품일' if len(ids)==1 else '납품일 비교'}
    result = {'kind':'documents','mode':'delivery_date_comparison' if gap else 'recorded_schedule',
              'schedule_subject':'납품일','points':[],'sources':[],'answerable':False}
    if gap and len(projects)!=2:
        return context,{**result,'message':'비교할 두 프로젝트의 이름을 확인해 주세요.'}
    if actual:
        from work.v3.answer_meaning import completion_answer
        status=completion_answer(w,c,projects,'장비 납품 완료됐어?',scope)
        if status and status['answerable']:
            return context,status
    snapshots = [(p,delivery_snapshot([d for d in docs if d['project_id']==p['id']],earliest=original)) for p in projects]
    if any(row is None for _,row in snapshots):
        if original:
            return None
        return context,{**result,'message':'조회한 회의록에서 최종 합의 날짜를 확실히 확인하지 못했어요.'}
    for p,(doc,line,value,changed) in snapshots:
        lines = [line]
        text = (f'최초로 기록된 합의 납품일은 {value.isoformat()}이에요.' if original
                else f'장비 납품일은 {value.isoformat()}로 합의했어요.')
        if reason or draft:
            from work.v3.answer_meaning import clauses
            stated = [(ref,clause) for ref in document_lines(doc) for clause in clauses(ref['text'])
                      if re.search(DELIVERY,clause) and re.search(r'연기|변경|미룬|미뤄',clause)
                      and (CAUSAL_WORDING.search(clause) or re.search(r'늦어(?:져|서)?\s|(?:이유|사유)(?:다|이다|임)$',clause))]
            if not changed or len(stated)!=1:
                return context,{**result,'message':'최종 납품일은 확인했지만, 연기 이유를 명시한 문장을 찾지 못했어요.'}
            ref, text = stated[0]
            if ref['id']!=line['id']:
                lines.append(ref)
            if draft:
                text='안녕하세요. '+re.sub(r'합의했다$', '합의했습니다', text)+'.'
        sid = f'S{len(result["sources"])+1}'
        source = source_for(doc,p,sid,lines)
        result['sources'].append({**source,'exact_highlights':source['line_ids']})
        result['points'].append({'project_id':p['id'],'project_name':p['name'],'text':text,'sources':[sid]})
    result.update(answerable=True,message=(f'두 프로젝트의 최종 합의 납품일 차이는 '
                  f'{abs((snapshots[1][1][2]-snapshots[0][1][2]).days)}일이에요.' if gap else '회의록에서 확인한 내용이에요.'))
    if draft:
        result.update(mode=VALUE_PRESENTATION,message='고객에게 전달할 문장 초안이에요.')
    if actual:
        result['message']='회의록에서 납품일 합의는 확인했지만, 실제 납품 여부는 확인하지 못했어요.'
    return context,result


def titles_for(w,c,pid):
    return sorted({e['title'] for e in w.all_records(c,'change_event')
                   if e.get('project_id')==pid and not e.get('deleted_at')
                   and not e.get('superseded_by_revision') and e.get('review_state')!='제외'})


def record_value_followup(w,c,actor,question,previous,project_id=None,meeting_id=None):
    from work.v3.answer_meaning import clauses, numbers
    from work.v3.content_query import CAUSAL_WORDING
    from work.v3.conversation_context import cited_topic
    from work.v3.question_scope import in_scope
    from work.v17.evidence_text import coverage, topic_terms

    latest = CURRENT_AGREEMENT.fullmatch(question)
    reason = REQUEST_REASON.fullmatch(question)
    request = REQUEST_VALUE.fullmatch(question)
    test = TEST_AGREEMENT.fullmatch(question)
    if test and not meeting_id and previous:
        return mentioned_test_value(w,c,actor,question,test['field'],previous,project_id)
    if not (latest or reason or request) or meeting_id or not previous:
        return None
    old = previous.get('context', {})
    ids = old.get('project_ids', [])
    title = old.get('subject', '')
    if len(ids) != 1 or not title or old.get('meeting_ids') or project_id not in (None,ids[0]):
        return None
    pid = ids[0]
    tools = ReadTools(w,c,actor)
    project = next((p for p in tools.projects() if p['id']==pid),None)
    if not project or title not in titles_for(w,c,pid):
        return None
    docs = tools.meetings(ids)
    prior = previous.get('job', {}).get('result', {})
    if not prior.get('answerable') or not cited_topic(title,prior,docs):
        return None
    scope = {'mode':'current','start':None,'end':None} if latest else old.get('time_scope',{})
    context = {'query':question,'project_id':pid,'project_ids':ids,'subject':title,'meeting_ids':[],
               'time_scope':scope,'record_followup':True,'label':project['name']+' · '+title}
    if latest:
        query=title+'는 얼마야?'
        result=policy.recorded_agreements(w,c,[project],query)
        return (context,result) if result else None

    if request and compact(request['field']) not in {compact(title), *(compact(word) for word in title.split())}:
        return None
    measured = measurement_key(reason) if reason else None
    docs_by_id = {doc['meeting_id']:doc for doc in docs if in_scope(doc,scope)}
    candidates = []
    events, meetings = tools.changes(ids)
    cause = re.compile(CAUSAL_WORDING.pattern+r'|하기\s*위해|[가-힣]+고자')
    terms = topic_terms(title)
    for event in events:
        mid = event.get('meeting_id')
        if mid not in docs_by_id or event.get('business_state')!='요청' or event.get('title')!=title:
            continue
        value = event.get('after','').strip()
        if not value or measured and not measurement_matches(value,measured):
            continue
        source = policy.event_source(event,meetings[mid],project)
        if not source or not any(re.search(r'요청|제안',clause) and policy.clean(value) in policy.clean(clause)
                                 and numbers(value)<=numbers(clause) and coverage(clause,terms)==1
                                 and (not reason or cause.search(clause))
                                 for clause in clauses(source['text'])):
            continue
        candidates.append(source)
    if len(candidates)!=1:
        return None
    source = candidates[0]
    text = source['text']
    source = {**source,'id':'S1','exact_highlights':source['line_ids']}
    return context, {'kind':'documents','mode':'requested_value','answerable':True,
                     'message':'회의록에 기록된 요청이에요.',
                     'points':[{'text':text,'project_id':pid,'project_name':project['name'],'sources':['S1']}],
                     'sources':[source],'notice':describe_scope(scope)}


def mentioned_test_value(w,c,actor,question,field,previous,project_id):
    prior=previous.get('job',{}).get('result',{})
    if prior.get('mode')!='project_mention' or not prior.get('answerable'):
        return None
    checked=presentation_sources(w,c,actor,prior,[s['id'] for s in prior.get('sources',[])])
    if len(checked)!=1:
        return None
    source,lines=checked[0]
    pid=source['project_id']
    if project_id not in (None,pid) or not source.get('date') or not any(
            re.search(r'시험|테스트|실험',line['text']) for line in lines):
        return None
    tools=ReadTools(w,c,actor)
    project=tools.projects([pid])[0]
    events,_=tools.changes([pid])
    cited_lines={line['id'] for line in lines}
    titles={e['title'] for e in events if e.get('meeting_id')==source['meeting_id']
            and e.get('business_state')=='확정' and cited_lines.intersection(e.get('evidence',[]))
            and compact(field) in {compact(e['title']),*(compact(word) for word in e['title'].split())}}
    if len(titles)!=1:
        return None
    title=titles.pop()
    scope={'mode':'as_of','start':None,'end':source['date']}
    query=title+'는 얼마야?'
    answer=policy.recorded_agreements(w,c,[project],query,{**scope,'value_question':query,'notice':describe_scope(scope)})
    if not answer or not any(value['since']==source['date'] for value in answer.get('values',[])):
        return None
    context={'query':question,'project_ids':[pid],'project_id':pid,'subject':title,
             'time_scope':scope,'meeting_ids':[],'record_followup':True,'label':project['name']+' · '+title}
    return context,answer


def historical_value_reason(w,c,actor,question,past,projects,project_id=None,meeting_id=None):
    from work.v3.answer_meaning import clauses, numbers
    from work.v3.content_query import CAUSAL_WORDING
    from work.v17.evidence_text import coverage, topic_terms

    if meeting_id or not re.match(r'^(?:아까|앞서|방금)\s',question) or '왜' not in question:
        return None
    named=policy.name_matches(projects,question)
    if (len(named)!=1 or project_id not in (None,named[0]['id'])
            or not RETURN_TO_REASON.fullmatch(strip_labels(question,named).strip())):
        return None
    project=named[0]
    pid=project['id']
    for message in reversed(past[-12:]):
        result=message.get('job',{}).get('result',{})
        values=[value for value in result.get('values',[]) if value['project_id']==pid]
        if message.get('state')=='done' and values:
            break
    else:
        return None
    if len(values)!=1 or result.get('mode')!='baseline':
        return None
    value=values[0]
    bounds=message.get('context',{}).get('time_scope',{})
    terms=topic_terms(value['title'])
    sources=presentation_sources(w,c,actor,result,value.get('sources',[]))
    matches=[]
    for source,lines in sources:
        if source.get('project_id')!=pid or source.get('date')!=value.get('since'):
            continue
        for line in lines:
            for sentence in clauses(line['text']):
                if (coverage(sentence,terms)==1 and policy.clean(value['value']) in policy.clean(sentence)
                        and numbers(value['value'])<=numbers(sentence)
                        and AGREEMENT.search(sentence) and not UNSETTLED.search(sentence)
                        and (CAUSAL_WORDING.search(sentence) or re.search(r'하기\s*위해|[가-힣]+고자',sentence))):
                    matches.append((source,line,sentence))
    if len(matches)!=1:
        return None
    source,line,answer=matches[0]
    context={'query':question,'project_id':pid,'project_ids':[pid],'subject':value['title'],
             'time_scope':bounds,'meeting_ids':[],'record_followup':True,
             'label':project['name']+' · '+value['title']}
    sid=source['id']
    return context,{'kind':'documents','mode':'agreement_reason','answerable':True,
                    'message':'앞서 확인한 합의의 원문에 적힌 이유예요.',
                    'points':[{'text':answer,'project_id':pid,'project_name':project['name'],'sources':[sid]}],
                    'sources':[{**source,'exact_highlights':[line['id']]}],'notice':describe_scope(bounds)}


CHANGE_REQUEST_VALUE = re.compile(
    r'(?:에서|의)?\s*(?:고객(?:사)?[이가]\s*)?(?:변경을\s*)?요청한\s+'
    r'(?P<field>[가-힣][가-힣\s]{1,30}?)'
    r'(?:(?:은|는|이|가)\s*얼마(?:야|였어(?:요)?|였나요|인가요)'
    r'|\s*(?:값|수치)(?:을|를|만)?\s*(?:알려|보여)\s*(?:줘(?:요)?|주세요))[?!.\s]*'
)
REQUEST_BACKGROUND = re.compile(
    r'(?<=[.!?])\s*(?:우리\s*)?(?:기존|이전|종전)\s*(?:기준(?:값)?|합의값)(?:이랑|과|와)\s*'
    r'헷갈(?:리네|려(?:요)?|립니다)[.!?\s]*$'
)
HOLD_REASON_FOLLOWUP = re.compile(
    r'(?:(?:그럼|그러면)\s*)?(?:왜\s*(?:그\s*)?(?:변경안|요청|제안)(?:이|가|은|는)?\s*'
    r'보류(?:됐|되었|된\s*거)(?:어(?:요)?|야|지|나요)|'
    r'(?:그\s*)?(?:변경안|요청|제안)(?:을|를|이|가)?\s*보류(?:한|된)\s*'
    r'(?:이유|사유)(?:는|가)?\s*(?:뭐야|뭐였어|무엇인가요)?)[?!.\s]*'
)
REQUEST_LINE = re.compile(r'요청했|요청함|요청한다|달라고\s*했|제안했')
REQUEST_MEASUREMENT = re.compile(
    rf'(?<![\w.,+\-−])(?P<value>{NUMBER})\s*'
    rf'(?P<unit>{UNIT}|[a-zA-Z℃°%µμ]+[23²³]?(?:/[a-zA-Z]+[23²³]?)?|개/분|초|분|시간|배|대|회)'
    r'(?![a-zA-Z0-9/])',re.I)
HOLD_DECISION = re.compile(r'(?<!미)보류(?:했|하였|함|됐|되었|하기로\s*했)')
HOLD_REASON = re.compile(r'(?:사유|이유|원인)(?:은|는|\s*[:：])\s*[^.!?。\n]{3,170}')
AGENDA = re.compile(r'^\s*(?:\d+[.)]\s+|#{1,4}\s+)')
VALUE_TARGET = r'(?:적용값|설정값|기준\s*값|기준\s*수치|기준|값|수치|숫자)'
VALUE_ASK = (
    r'(?:얼마(?:야|지|인가요|였어|였더라)|몇(?:이야|이었지|이었어|이었더라)|뭐(?:야|였어|였지)|'
    r'(?:(?:좀|다시)\s*)?(?:알려|보여|확인해)\s*(?:줘(?:요)?|주세요))'
)
VALUE_REFERENCE = re.compile(
    rf'(?:(?:지금|현재)\s*(?:적용(?:하고\s*있|하)는|쓰는|사용하는)\s*{VALUE_TARGET}'
    rf'|(?:(?:아까|앞서|전에|지난번|어제)\s*(?:(?:말|얘기|확인)한\s*)?|'
    rf'(?:요청|합의|확정)(?:했|하였)던\s*){VALUE_TARGET}'
    rf'|그\s*(?:값|수치|숫자)|그거|그(?:거|것)\s*(?:최종|지금|현재|기존)\s*(?:값|수치|숫자)|'
    rf'바꾸기로\s*했던\s*(?:게|값)|'
    rf'그\s*(?:설비|장비)(?:는|가)?\s*어떤\s*값으로)'
    rf'(?:은|는|이|가|을|를)?\s*(?:(?:지금|현재)\s*)?'
    rf'(?:{VALUE_ASK}|정했(?:어|지|나요)|좀)?[?!.\s]*'
)
PENDING_REQUESTS = re.compile(
    r'(?:(?:아직\s*)?결론(?:이|은)?\s*(?:안\s*난|나지\s*않은)|'
    r'미결(?:인)?|결정(?:이|은)?\s*(?:안\s*된|되지\s*않은))\s*'
    r'(?:변경\s*)?요청(?:들)?(?:만|을|은)?\s*(?:보여|알려)\s*(?:줘(?:요)?|주세요)[?!.\s]*'
)


def pending_change_requests(w,c,actor,question,project_id=None,meeting_id=None):
    if meeting_id or not PENDING_REQUESTS.fullmatch(question):
        return None
    reader=ReadTools(w,c,actor)
    projects=reader.projects([project_id] if project_id else None)
    by_id={p['id']:p for p in projects}
    events,meetings=reader.changes(list(by_id))
    groups={}
    today=w.now()[:10]
    for event in events:
        project=by_id[event['project_id']]
        source=policy.event_source(event,meetings[event['meeting_id']],project)
        if not source or not source['date'] or source['date']>today:
            continue
        key=(project['id'],event.get('topic_id') or (event['category'],compact(event['title'])))
        groups.setdefault(key,[]).append((event,source))
    points,sources=[],[]
    for rows in groups.values():
        latest=max(source['date'] for _,source in rows)
        current=[(event,source) for event,source in rows if source['date']==latest]
        if any(event['business_state'] not in ('요청','보류') for event,_ in current):
            continue
        for event,source in current:
            if event.get('review_state')!='확인됨' or not re.search(r'요청|보류|제안',source['text']):
                continue
            sid='S'+str(len(sources)+1)
            sources.append({**source,'id':sid,'exact_highlights':source['line_ids']})
            points.append({'text':source['text'],'sources':[sid],'project_id':event['project_id'],
                           'project_name':source['project_name']})
    context={'query':question,'project_ids':list(by_id),'project_id':project_id,
             'label':by_id[project_id]['name'] if project_id else '열람 가능한 전체 프로젝트'}
    return context,{'kind':'documents','mode':'pending_change_requests','answerable':bool(points),
                    'message':('최신 변경 기록에서 아직 합의되지 않은 요청과 보류 항목을 모았어요.' if points else
                               '조회 범위의 확인된 변경 기록에서 미결 요청을 찾지 못했어요.'),
                    'points':points,'sources':sources}


def _record_clarification(question, message):
    return ({'query':question,'project_ids':[]},
            {'kind':'clarification','answerable':False,'message':message,'points':[],'sources':[]})


def acceptance_status(w,c,actor,question,previous,project_id=None,meeting_id=None):
    match=ACCEPTANCE_STATUS.fullmatch(question)
    if not match or meeting_id:
        return None
    from work.v3.chat_state import memory
    prior=memory(w,c,actor,previous)
    ids=[project_id] if project_id else prior.get('project_ids',[])
    test=match['test'].upper()
    if len(ids)!=1:
        return _record_clarification(question,f'어느 프로젝트의 {test} 진행 여부를 확인할까요?')
    projects=ReadTools(w,c,actor).projects(ids)
    if not projects:
        return _record_clarification(question,f'어느 프로젝트의 {test} 진행 여부를 확인할까요?')
    result=completion_answer(w,c,projects,f'{test} 완료됐어요?',{})
    if not result['answerable']:
        result['message']=f'조회한 회의록에서 {test} 실시 여부를 확인할 수 있는 기록을 찾지 못했어요.'
    return {'query':question,'project_ids':ids,'project_id':ids[0],'label':projects[0]['name']},result


def _request_matches(reader,ids,field):
    candidates=[]
    for doc in reader.meetings(ids):
        for line in document_lines(doc):
            text=line['text']
            if (compact(field) in compact(text) and ('고객' in text or '[고객사]' in text)
                    and REQUEST_LINE.search(text) and not re.search(r'요청하지\s*않|요청\s*여부',text)
                    and request_amount(text) is not None):
                candidates.append((doc,line))
    return candidates


def request_amount(text):
    amounts=list(REQUEST_MEASUREMENT.finditer(text))
    if len(amounts)==1:
        return measurement_key(amounts[0])
    if len(amounts)==2 and re.fullmatch(r'\s*에서\s*',text[amounts[0].end():amounts[1].start()]):
        if re.match(r'\s*(?:으로|로)\s*(?:올려|높여|낮춰|줄여|변경해|바꿔)',text[amounts[1].end():]):
            return measurement_key(amounts[1])
    return None


REQUEST_OUTCOME = re.compile(
    r'(?:(?:그럼|그러면|그\s*후에|이후에|나중에)\s*)?'
    r'(?:그\s*)?(?:요청|변경안)(?:은|는|이|가)?\s*(?:결국\s*)?'
    r'어떻게\s*(?:정리|처리|결정)(?:됐|되었)(?:어(?:요)?|지|나요)[?!.\s]*'
)


def requested_change_outcome(reader,question,focus):
    pid=focus['project_id']
    try:
        project=reader.projects([pid])[0]
        original=reader.original(focus['meeting_id'],fingerprint=focus['fingerprint'],line_ids=[focus['line_id']])
    except HTTPException:
        return _record_clarification(question,'앞선 변경 요청의 원문을 다시 조회해 주세요.')
    amount=request_amount(original['lines'][0]['text'])
    if amount is None:
        return _record_clarification(question,'어떤 변경 요청의 결과를 볼까요?')
    events,meetings=reader.changes([pid])
    candidates=[]
    outcome_words={'확정':r'합의했|합의하였|확정했|확정됐|하기로\s*합의',
                   '철회':r'철회했|철회하였|취소했', '보류':HOLD_DECISION.pattern}
    for event in events:
        state=event['business_state']
        if (compact(event['title'])!=compact(focus['field']) or state not in outcome_words
                or not any(measurement_key(m)==amount for m in REQUEST_MEASUREMENT.finditer(event.get('after','')))):
            continue
        source=policy.event_source(event,meetings.get(event['meeting_id']),project)
        if (source and source['date']>=original['date']
                and any(measurement_key(m)==amount for m in REQUEST_MEASUREMENT.finditer(source['text']))
                and re.search(outcome_words[state],source['text'])):
            candidates.append((source['date'],source))
    context={'query':question,'project_id':pid,'project_ids':[pid],'subject':focus['field'],
             'label':project['name']+' · '+focus['field'],'requested_change':focus}
    if not candidates:
        return context,{'kind':'documents','answerable':False,'points':[],'sources':[],
                        'message':'같은 변경 요청의 후속 결정 기록을 확인하지 못했어요.'}
    latest=max(day for day,_ in candidates)
    sources=[dict(source,id=f'S{i}',exact_highlights=source['line_ids'])
             for i,source in enumerate((s for day,s in candidates if day==latest),1)]
    return context,{'kind':'documents','mode':'requested_change_outcome','answerable':True,
                    'message':'같은 변경 요청의 가장 최근 결정 기록이에요.','sources':sources,
                    'points':[{'text':s['text'],'project_id':pid,'project_name':project['name'],
                               'sources':[s['id']]} for s in sources]}


def requested_change_conversation(w,c,actor,question,previous,projects,project_id=None,meeting_id=None):
    """Keep a requested value and a hold reason tied to one documented agenda."""
    if meeting_id:
        return None
    reader=ReadTools(w,c,actor)
    if REQUEST_OUTCOME.fullmatch(question):
        focus=(previous or {}).get('context',{}).get('requested_change')
        if not focus or project_id not in (None,focus['project_id']):
            return _record_clarification(question,'어느 프로젝트의 어떤 변경 요청 결과를 볼까요?')
        return requested_change_outcome(reader,question,focus)
    if HOLD_REASON_FOLLOWUP.fullmatch(question):
        clarify='어느 프로젝트의 어떤 변경안이 보류된 이유를 볼까요?'
        focus=(previous or {}).get('context',{}).get('requested_change')
        if not focus or project_id not in (None,focus['project_id']):
            return _record_clarification(question,clarify)
        try:
            project=reader.projects([focus['project_id']])[0]
            reader.original(focus['meeting_id'],fingerprint=focus['fingerprint'],line_ids=[focus['line_id']])
            doc=reader.meetings([project['id']],meeting_ids=[focus['meeting_id']])[0]
        except HTTPException:
            return _record_clarification(question,clarify)
        block=[]
        for line in document_lines(doc):
            if AGENDA.match(line['text']):
                if any(item['id']==focus['line_id'] for item in block):
                    break
                block=[]
            block.append(line)
        request_lines=[line for line in block if REQUEST_LINE.search(line['text'])]
        if len(request_lines)!=1 or request_lines[0]['id']!=focus['line_id']:
            return _record_clarification(question,clarify)
        reasons={}
        for index,line in enumerate(block):
            hold=HOLD_DECISION.search(line['text'])
            if not hold or re.search(r'보류(?:하지|가\s*아니)|보류\s*여부',line['text']):
                continue
            if HOLD_REASON.search(line['text'],hold.end()):
                reasons[line['id']]=[line]
            elif index+1<len(block):
                following=block[index+1]
                if re.match(r'^(?:\[[^]]+\]\s*)?(?:사유|이유|원인)(?:은|는|\s*[:：])',following['text']):
                    if HOLD_REASON.search(following['text']):
                        reasons[following['id']]=[line,following]
        if not reasons:
            context={'query':question,'project_id':project['id'],'project_ids':[project['id']],
                     'subject':focus['field'],'requested_change':focus}
            return context,{'kind':'documents','answerable':False,'points':[],'sources':[],
                            'message':'해당 변경 요청과 같은 안건의 원문에서 보류 이유를 확인하지 못했어요.'}
        if len(reasons)>1:
            return _record_clarification(question,clarify)
        proof=next(iter(reasons.values()))
        mode,message='requested_change_hold_reason','같은 안건의 회의록에 적힌 보류 이유예요.'
    else:
        if '요청한' not in question:
            return None
        named=policy.name_matches(projects,question)
        ids=[project_id] if project_id and not named else [p['id'] for p in named]
        if len(ids)!=1 or project_id not in (None,ids[0]):
            return None
        project=reader.projects(ids)[0]
        match=CHANGE_REQUEST_VALUE.fullmatch(REQUEST_BACKGROUND.sub('',strip_labels(question,[project])).strip())
        if not match:
            return None
        field=match['field'].strip()
        candidates=_request_matches(reader,ids,field)
        if not candidates:
            return ({'query':question,'project_id':project['id'],'project_ids':ids,'subject':field},
                    {'kind':'documents','answerable':False,'points':[],'sources':[],
                     'message':f"'{project['name']}'의 회의록에서 {field}의 고객 요청값을 확인하지 못했어요."})
        if len(candidates)!=1:
            return _record_clarification(question,'같은 항목의 고객 요청이 여러 건 있어요. 회의일이나 요청을 더 구체적으로 알려주세요.')
        doc,line=candidates[0]
        focus={'project_id':project['id'],'meeting_id':doc['meeting_id'],
               'fingerprint':doc['fingerprint'],'line_id':line['id'],'field':field}
        mode,message='requested_change_value','회의록에 적힌 고객의 변경 요청이에요.'
        proof=[line]
    source=source_for(doc,project,'S1',proof)
    source['exact_highlights']=source['line_ids']
    context={'query':question,'project_id':project['id'],'project_ids':[project['id']],
             'subject':focus['field'],'label':project['name']+' · '+focus['field'],
             'time_scope':{},'requested_change':focus}
    return context,{'kind':'documents','mode':mode,'answerable':True,'message':message,
                    'points':[{'text':source['text'],'project_id':project['id'],
                               'project_name':project['name'],'sources':['S1']}],
                    'sources':[source]}


def contextual_record_value(w,c,actor,question,previous,project_id=None,meeting_id=None):
    wording=question.strip()
    if meeting_id or not VALUE_REFERENCE.fullmatch(wording) or compact(wording)=='그거':
        return None
    old=(previous or {}).get('context',{})
    result=(previous or {}).get('job',{}).get('result',{})
    reader=ReadTools(w,c,actor)
    focus=old.get('requested_change')
    values=result.get('values',[])
    if focus:
        pid,field=focus['project_id'],focus['field']
    elif len(values)==1 and result.get('mode')=='baseline':
        pid,field=values[0]['project_id'],values[0]['title']
    else:
        pid,field=None,None
    clarify='어느 프로젝트의 어떤 항목을 확인할까요?'
    if not pid or project_id not in (None,pid):
        return _record_clarification(question,clarify)
    try:
        project=reader.projects([pid])[0]
        if focus:
            original=reader.original(focus['meeting_id'],fingerprint=focus['fingerprint'],line_ids=[focus['line_id']])
        else:
            source_ids=values[0].get('sources',[])
            if not source_ids or not presentation_sources(w,c,actor,result,source_ids):
                return _record_clarification(question,clarify)
    except HTTPException:
        return _record_clarification(question,clarify)
    context={'query':question,'project_id':pid,'project_ids':[pid],'subject':field,'label':project['name']+' · '+field}
    if '요청' in question or focus and not re.search(r'기준|적용|설정|합의|확정|현재|지금',question):
        if not focus:
            candidates=_request_matches(reader,[pid],field)
            if len(candidates)!=1:
                return _record_clarification(question,'어느 회의의 고객 요청값을 확인할까요?')
            doc,line=candidates[0]
            focus={'project_id':pid,'meeting_id':doc['meeting_id'],'fingerprint':doc['fingerprint'],
                   'line_id':line['id'],'field':field}
            proof=[line]
        else:
            doc,proof=original,original['lines']
        source=source_for(doc,project,'S1',proof)
        source['exact_highlights']=source['line_ids']
        return {**context,'requested_change':focus},{
            'kind':'documents','mode':'requested_change_value','answerable':True,
            'message':'회의록에 적힌 고객의 변경 요청이에요.','sources':[source],
            'points':[{'text':source['text'],'project_id':pid,'project_name':project['name'],'sources':['S1']}]}
    query=field+'은 얼마야?'
    day=values[0].get('since') if values and re.match(r'지난번|전에|아까|앞서',wording) else None
    scope={'mode':'as_of','start':None,'end':day,'value_question':query} if day else None
    if re.match(r'어제',wording):
        return _record_clarification(question,'앞서 확인한 기준값을 다시 볼까요? 회의일 기준이면 날짜를 알려주세요.')
    answer=policy.recorded_agreements(w,c,[project],query,scope)
    return context,answer or {'kind':'documents','answerable':False,'points':[],'sources':[],
                              'message':f"'{project['name']}'의 회의록에서 {field}의 확인된 합의값을 찾지 못했어요."}


HISTORICAL_CUTOFF = re.compile(
    rf'(?:(?:그럼|그러면)\s*)?(?P<date>{DATE.pattern})\s*(?:기준(?:에는?|으로는?|으론)?|에는)[?!.\s]*'
)
DATED_REQUEST_VALUE = re.compile(
    r'(?:그때|당시)\s*(?:고객(?:사)?(?:이|가|은|는)\s*)?'
    r'(?:원했던|요청한)\s*(?:값|숫자|수치)(?:만|은|을)?\s*(?:알려|보여)\s*(?:줘(?:요)?|주세요)[?!.\s]*'
)


def historical_agreement_followup(w,c,actor,question,previous,project_id=None,meeting_id=None):
    cutoff = HISTORICAL_CUTOFF.fullmatch(question)
    requested = DATED_REQUEST_VALUE.fullmatch(question)
    if meeting_id or not previous or not (cutoff or requested):
        return None
    from work.v3.conversation_context import cited_topic
    from work.v3.chat_state import memory
    from work.v3.question_scope import in_scope

    reader=ReadTools(w,c,actor)
    prior=previous.get('job',{}).get('result',{})
    source_projects={source['project_id'] for source in prior.get('sources',[])}
    if not prior.get('answerable') or len(source_projects)!=1:
        return None
    pid=next(iter(source_projects))
    if project_id not in (None,pid):
        return None
    project=reader.projects([pid])[0]
    docs=reader.meetings([pid])
    old=memory(w,c,actor,previous)
    matched=matching_titles(w,c,pid,old.get('subject') or strip_labels(previous['question'],[project]))
    if len(matched)!=1:
        return None
    field=matched[0]
    if not cited_topic(field,prior,docs):
        return None
    canonical=field+'는 얼마야?'
    scope=plan_question(cutoff['date']+' 기준 '+canonical,docs) if cutoff else old.get('time_scope',{})
    if scope.get('message'):
        return _record_clarification(question,scope['message'])
    if scope.get('mode')!='as_of':
        return None
    context={'query':canonical,'project_id':pid,'project_ids':[pid],'subject':field,'meeting_ids':[],
             'time_scope':scope,'label':project['name']+' · '+field,'record_followup':True}
    if cutoff:
        result=policy.recorded_agreements(w,c,[project],canonical,scope)
        return context,result or {'kind':'documents','answerable':False,'points':[],'sources':[],
                                  'message':'해당 기준일까지의 합의값을 원문에서 확인하지 못했어요.'}
    candidates=[(doc,line) for doc,line in _request_matches(reader,[pid],field) if in_scope(doc,scope)]
    if not candidates:
        return context,{'kind':'documents','answerable':False,'points':[],'sources':[],
                        'message':'해당 기준일까지의 회의록에서 이 항목의 고객 요청값을 확인하지 못했어요.'}
    latest=max(doc['date'] for doc,_ in candidates)
    selected=[(doc,line) for doc,line in candidates if doc['date']==latest]
    if len(selected)!=1:
        return _record_clarification(question,'그 날짜에 같은 항목의 요청값이 여러 건 있어요. 어느 요청인지 알려주세요.')
    doc,line=selected[0]
    source=source_for(doc,project,'S1',[line])
    source['exact_highlights']=source['line_ids']
    return context,{'kind':'documents','mode':'requested_change_value','answerable':True,
                    'message':'해당 기준일까지 확인된 가장 최근 고객 요청값이에요.','notice':describe_scope(scope),
                    'points':[{'text':line['text'],'project_id':pid,'project_name':project['name'],'sources':['S1']}],
                    'sources':[source]}


def matching_titles(w,c,pid,wording):
    key=compact(wording)
    if not key:
        return []
    titles=titles_for(w,c,pid)
    exact=[title for title in titles if compact(title)==key]
    return exact or [title for title in titles if compact(title) in key]


VERIFY_AGREEMENT = re.compile(
    rf'(?P<number>{NUMBER})(?:\s*(?P<unit>{UNIT}))?(?:은|는|이|가)?\s*'
    r'(?:이미\s*)?(?:합의|확정|승인)(?:\s*(?:맞|됐|되었|된\s*적\s*있|\s*끝난\s*거))'
    r'(?:습니까|나요|아요|았어요|어(?:요)?|야|지|요)[?!.\s]*$', re.I
)


def verify_agreement_amount(w,c,actor,question,previous,projects,project_id=None,meeting_id=None):
    match=VERIFY_AGREEMENT.search(question)
    if not match or meeting_id:
        return None
    prior=(previous or {}).get('context',{})
    named=policy.name_matches(projects,question[:match.start()])
    ids=[p['id'] for p in named] or ([project_id] if project_id else prior.get('project_ids',[]))
    if len(ids)!=1 or project_id not in (None,ids[0]):
        return None
    reader=ReadTools(w,c,actor)
    pid=ids[0]
    project=reader.projects(ids)[0]
    leading=strip_labels(question[:match.start()],[project])
    leading=re.sub(r'\bslit(?:ting)?\s+width\b','절단 폭',leading,flags=re.I).strip()
    titles=matching_titles(w,c,pid,leading)
    if not titles and compact(leading) in ('','그럼','그러면'):
        titles=matching_titles(w,c,pid,prior.get('subject',''))
    events,meetings=reader.changes(ids)
    number,unit=match.group('number','unit')
    measured=MEASUREMENT_TERM.fullmatch(number+' '+unit) if unit else None
    if unit and not measured:
        return None
    expected=measurement_key(measured) if measured else None
    def supports(text):
        return (measurement_matches(text,expected) if expected
                else any(amount['value']==number for amount in MEASUREMENT_TERM.finditer(text)))

    continuing=not named and compact(leading) in ('','그럼','그러면')
    scope=prior.get('time_scope',{}) if continuing else {}
    from work.v3.question_scope import in_scope
    from work.v3.answer_meaning import clauses
    if not titles and named and compact(leading) in ('','은','는','이','가','의') and unit:
        titles=list(dict.fromkeys(event['title'] for event in events
                                  if supports(event.get('after','')) and policy.event_source(
                                      event,meetings.get(event['meeting_id']),project)))
    if not titles and named and compact(leading) in ('','은','는','이','가','의') and unit:
        proof=unagreed_amount_original(reader,project,supports)
        if proof:
            doc,line=proof
            source=source_for(doc,project,'S1',[line])
            source['exact_highlights']=source['line_ids']
            return ({'query':question,'project_id':pid,'project_ids':ids,'label':project['name']},
                    {'kind':'documents','mode':'recorded_agreement_check','answerable':True,
                     'message':'그 값의 합의 여부를 직접 언급한 원문이에요.',
                     'points':[{'text':line['text'],'project_name':project['name'],'project_id':pid,'sources':['S1']}],
                     'sources':[source]})
    if len(titles)!=1:
        return _record_clarification(question,'어떤 항목의 합의 여부를 확인할까요?')
    field=titles[0]
    state_re={'확정':r'합의했|합의하였|확정했|확정됐|하기로\s*합의|승인했',
              '보류':HOLD_DECISION.pattern,'철회':r'철회했|취소했','요청':REQUEST_LINE.pattern}
    denial=r'(?:합의|확정|승인)(?:하지\s*않|되지\s*않|하지\s*못|되지\s*못)|미합의|미확정'
    candidates=[]
    for event in events:
        state=event['business_state']
        if event['title']!=field or state not in state_re or not supports(event.get('after','')):
            continue
        source=policy.event_source(event,meetings.get(event['meeting_id']),project)
        if source and in_scope(source,scope) and any(supports(clause) and (
                state=='요청' and re.search(denial,clause)
                or re.search(state_re[state],clause) and not re.search(r'하지\s*않|되지\s*않|않기로',clause)
            ) for clause in clauses(source['text'])):
            candidates.append((state,source))
    context={'query':question,'project_id':pid,'project_ids':ids,'subject':field,'time_scope':scope,
             'label':project['name']+' · '+field,'record_followup':True}
    if not candidates:
        return context,{'kind':'documents','answerable':False,'points':[],'sources':[],
                        'message':'조회한 변경 기록에서 그 값의 합의 여부를 확인하지 못했어요.'}
    states={'요청':0,'보류':1,'확정':2,'철회':3}
    candidates.sort(key=lambda pair:(pair[1]['date'],states[pair[0]]),reverse=True)
    sources=[dict(source,id=f'S{i}',exact_highlights=source['line_ids'])
             for i,(_,source) in enumerate(candidates[:5],1)]
    return context,{'kind':'documents','mode':'recorded_agreement_check','answerable':True,
                    'message':'해당 값에 관해 변경 기록과 회의록 원문에서 확인한 내용이에요.',
                    'points':[{'text':f"{s['date']} {s['text']}",'project_name':project['name'],
                               'project_id':pid,'sources':[s['id']]} for s in sources],
                    'sources':sources}


def unagreed_amount_original(reader,project,supports):
    """A project-wide amount may identify a pending item only if it occurs once."""
    rows=[(doc,line) for doc in reader.meetings([project['id']]) for line in document_lines(doc)
          if supports(line['text'])]
    if len(rows)!=1:
        return None
    doc,line=rows[0]
    if len(list(MEASUREMENT_TERM.finditer(line['text'])))!=1:
        return None
    if re.search(r'(?:합의|확정|승인)(?:하지\s*않|되지\s*않|하지\s*못|되지\s*못)|미합의|미확정',
                 line['text']):
        return doc,line
    return None


def lookup(w,c,project,ref):
    scope=ref.get('time_scope') or {}
    if scope.get('mode') not in (None,'current','as_of'):return None
    title=ref['title'];q=title+'는 얼마야?'
    plan={'mode':scope.get('mode') or 'current','start':None,'end':scope.get('end'),
          'value_question':q,'message':'','notice':describe_scope(scope)}
    result=policy.recorded_agreements(w,c,[project],q,plan)
    values=(result or {}).get('values',[])
    if len(values)!=1 or values[0]['title']!=title:return None
    value=values[0]['value'].strip();kind=None;unit='';key=None
    try:key=date.fromisoformat(value);kind='date'
    except ValueError:
        scalar=re.fullmatch(r'([-+]?\d+(?:\.\d+)?)\s*(m/min|mm|cm|℃|°C|bar|kPa|MPa|kg|kW|rpm|%)',value,re.I)
        if scalar:kind='number';key=Decimal(scalar[1]);unit=scalar[2]
    if not kind:return None
    return {'project_id':project['id'],'project_name':project['name'],'title':title,'value':value,
            'kind':kind,'unit':unit,'key':key,'since':values[0]['since'],
            'sources':result['sources'],'time_scope':scope}


def resolve_test_width(w, c, actor, question, past, context):
    from work.v3.answer_meaning import completion_question

    reference = re.search(r'(?<![가-힣])그\s*폭으로(?=$|[^가-힣])', question)
    if not reference or not completion_question(question) or context.get('clarify'):
        return False
    ids = context.get('project_ids', [])
    if len(ids) == 1:
        project = w.project(c, ids[0], actor)
        for message in reversed(past[-12:]):
            result = message.get('job', {}).get('result', {})
            if result.get('mode') in ('project_list', 'project_order', 'project_owner', 'meeting_lookup', 'count'):
                break
            values = [row for row in result.get('values', []) if row['project_id'] == project['id']
                      and row['title'].endswith('폭')]
            if not values:
                continue
            if len(values) == 1:
                row = values[0]
                verified = lookup(w, c, project, {
                    'title': row['title'], 'time_scope': message.get('context', {}).get('time_scope', {}),
                })
                if verified and verified['unit'].lower() == 'mm' and verified['value'] == row['value']:
                    width = re.sub(r'\s+', '', verified['value'])
                    context['query'] = question[:reference.start()] + row['title'] + ' ' + width + '로' + question[reference.end():]
                    context['scope_override'] = True
                    return True
            break
    context['clarify'] = '어느 폭으로 진행한 시험인지 확인이 필요해요. 폭의 항목명과 수치를 알려주세요.'
    return True


def references(w,c,projects,past,question,operation):
    from work.v3.conversations import subject_in
    refs=[];seen=set();group=None
    wanted_speed=operation=='units' and '속도' in question
    field_question=strip_labels(question,list(projects.values()))
    explicit_field=bool(re.search(ATTRIBUTE,field_question,re.I))
    for message in reversed(past[-12:]):
        result=message.get('job',{}).get('result',{});context=message.get('context',{})
        if message.get('state')!='done' or not result.get('answerable') or result.get('mode')=='social':continue
        if result.get('mode') in ('project_list','project_order','project_owner','meeting_lookup','count'):break
        prior_refs=context.get('value_references')
        if prior_refs:
            candidates=prior_refs
        else:
            ids=list(dict.fromkeys(s['project_id'] for s in result.get('sources',[])))
            candidates=[]
            for pid in ids:
                if pid not in projects:continue
                titles=titles_for(w,c,pid)
                title=context.get('subject')
                if title not in titles:title=subject_in(context.get('query') or message['question'],titles)
                if title:candidates.append({'project_id':pid,'title':title,'time_scope':context.get('time_scope',{})})
        for ref in candidates:
            pid=ref['project_id'];title=ref['title']
            if pid not in projects:continue
            titles=titles_for(w,c,pid)
            requested=subject_in(field_question,titles)
            if requested:
                title=requested;ref={**ref,'title':title}
            elif explicit_field:
                continue
            if title not in titles:continue
            if wanted_speed and '속도' not in title:continue
            if operation=='dates':
                if group is None:group=title
                if title!=group:continue
            identity=(pid,title)
            if identity in seen:continue
            seen.add(identity);refs.append(ref)
        if operation=='previous' and refs:break
        if operation=='dates' and refs and re.search(r'그(?:둘|두|셋|세|넷|네|\d)',compact(question)):break
        if len(refs)>=12:break
    return refs


def resolve(w,c,actor,question,past,project_id=None,meeting_id=None):
    if not past or meeting_id:return None
    q=compact(question)
    previous=next((m for m in reversed(past) if m.get('job',{}).get('result',{}).get('mode')!='social'),None)
    if not previous:return None
    old=previous.get('context',{});old_result=previous.get('job',{}).get('result',{})
    gap=VALUE_GAP.fullmatch(q)
    operation=('gap' if gap else 'units' if '단위' in q and re.search(r'같|다르|비교|환산',q) else
               'dates' if re.search(r'날짜|납품|납기|일정|검수|출하|출고|교육',q) and re.search(r'빠른|빠르|빨라|이른|늦|먼저|정렬|날짜순',q) else
               'previous' if re.search(r'원래|그전|변경전|이전값',q) and re.search(r'언제|얼마|값|몇|기준',q) and not re.search(r'회의록|원문',q) else None)
    projects={p['id']:p for p in w.all_records(c,'project') if not p.get('deleted_at') and actor['id'] in p['members']}
    named=policy.name_matches(list(projects.values()),question)
    if project_id:
        w.project(c,project_id,actor)
        projects={pid:p for pid,p in projects.items() if pid==project_id}
    select=bool(old_result.get('mode')=='value_comparison' and len(named)==1 and
                re.fullmatch(r'(?:그럼)?(?:프로젝트)?(?:것|거)?(?:만|은|는)?(?:다시)?(?:짧게|간단히)?(?:보여줘|알려줘|정리해줘)?',compact(strip_labels(question,named))))
    if not operation and not select:return None
    operation='select' if select else operation
    if operation!='previous' and not select and not re.search(r'두|둘|세|셋|네|넷|\d+|그|앞|비교|프로젝트|같은',q):return None
    refs=old.get('value_references',[]) if select else references(w,c,projects,past,question,operation)
    if named:refs=[r for r in refs if r['project_id'] in {p['id'] for p in named}]
    refs=[r for r in refs if r['project_id'] in projects]
    context={'query':question,'project_id':None,'project_ids':list(dict.fromkeys(r['project_id'] for r in refs)),
             'subject':refs[0]['title'] if refs and len({r['title'] for r in refs})==1 else '',
             'time_scope':{'mode':'current','start':None,'end':None},'meeting_ids':[],
             'scope_override':True,'label':'앞 대화의 등록 기록 기준','value_references':refs}
    def stop(text):
        return context,{'kind':'clarification','answerable':False,'message':text,'points':[],'sources':[],
                        'projects':[{'id':pid,'name':projects[pid]['name']} for pid in context['project_ids']]}
    if re.search(r'제외|빼고|말고|완료된|취소된|진행중|위험|평균|합계|삭제|수정해',q):
        return stop('이 비교에서는 해당 조건을 적용하지 못해요. 비교할 프로젝트와 항목을 직접 지정해 주세요.')
    if DATE.search(question):
        from work.v17.questions import corpus
        scope=plan_question(question,corpus(w,c,context['project_ids']))
        if scope.get('mode')!='as_of' or scope.get('message'):return stop(scope.get('message') or '비교할 기준일 하나를 지정해 주세요.')
        refs=[{**r,'time_scope':{k:scope.get(k) for k in ('mode','start','end')}} for r in refs]
    count_match=re.search(r'(두|둘|세|셋|네|넷|\d+)(?:개|프로젝트|속도|항목|값|중)',q)
    count=(int(count_match[1]) if count_match[1].isdigit() else {'두':2,'둘':2,'세':3,'셋':3,'네':4,'넷':4}[count_match[1]]) if count_match else None
    if count and len(refs)!=count:return stop('앞 대화에서 비교할 '+str(count)+'개 대상을 명확히 찾지 못했어요. 프로젝트와 항목을 지정해 주세요.')
    if not refs or operation not in ('previous','select') and len(refs)<2:return stop('비교할 프로젝트와 항목을 먼저 알려주세요.')
    rows=[lookup(w,c,projects[r['project_id']],r) for r in refs]
    if any(row is None for row in rows):return stop('비교 대상 중 합의값을 원문에서 확실히 확인하지 못한 항목이 있어요. 해당 항목의 변경 기록을 먼저 확인해 주세요.')
    focus=[];message='';mode='value_comparison'
    if operation=='previous':
        if len(rows)!=1:return stop('어느 프로젝트 항목의 이전 값을 볼까요?')
        current=rows[0];ref=refs[0]
        days=sorted({m.get('date','') for m in w.all_records(c,'meeting') if m.get('project_id')==ref['project_id']
                     and not m.get('deleted_at') and m.get('date','')<current['since']},reverse=True)
        older=None
        for day in days:
            candidate=lookup(w,c,projects[ref['project_id']],{**ref,'time_scope':{'mode':'as_of','start':None,'end':day}})
            if not candidate:return stop('이전 합의값을 원문에서 확실히 확인하지 못했어요. 과거 변경 기록을 확인해 주세요.')
            if candidate['value']!=current['value']:older=candidate;break
        if not older:return stop('등록된 기록에서 이 항목의 다른 이전 합의값을 확인하지 못했어요.')
        rows=[older];message=f"변경 전 {current['title']}은 {older['value']}입니다. 이후 기록된 합의값은 {current['value']}입니다."
        rows[0]['sources']=older['sources']+current['sources'];mode='previous_value'
    elif operation=='dates':
        if any(r['kind']!='date' for r in rows):return stop('날짜로 확인되는 항목끼리만 순서를 비교할 수 있어요.')
        reverse=bool(re.search(r'늦|내림',q));rows.sort(key=lambda r:r['key'],reverse=reverse)
        winner=bool(re.search(r'어느|어떤|뭐|누가|먼저.*(?:건|것)',q))
        focus=[r['project_id'] for r in rows if r['key']==rows[0]['key']] if winner else []
        message=(' · '.join(projects[pid]['name'] for pid in focus)+'의 날짜가 가장 '+('늦어요.' if reverse else '빨라요.')) if focus else '회의록에서 확인한 합의 날짜순입니다.'
    elif operation=='units':
        if any(r['kind']!='number' for r in rows):return stop('단위가 명시된 수치 항목을 지정해 주세요.')
        same=len({r['unit'].casefold().replace('℃','°c') for r in rows})==1
        message='기록된 단위는 같습니다. 서로 다른 항목의 값은 구분해서 보세요.' if same else '서로 다른 단위입니다. 기록된 숫자를 같은 척도로 비교하거나 서로 환산하지 않았습니다.'
    elif operation=='gap':
        if len(rows)!=2 or len({r['project_id'] for r in rows})!=2:
            return stop('앞 대화에서 비교할 두 프로젝트를 지정해 주세요.')
        if len({compact(r['title']) for r in rows})!=1 or any(r['kind']!='number' for r in rows):
            return stop('같은 항목의 수치 두 개를 지정해 주세요.')
        if len({(r['time_scope'].get('mode') or 'current', r['time_scope'].get('end')) for r in rows})!=1:
            return stop('비교할 두 값의 기준일을 같게 지정해 주세요.')
        units={r['unit'].casefold().replace('℃','도').replace('°c','도').replace('/','') for r in rows}
        if len(units)!=1 or gap['unit'] and gap['unit'] not in units:
            return stop('기록된 단위가 달라 수치 차이를 바로 비교하기 어려워요.')
        rows.sort(key=lambda r:r['key'],reverse=gap['order']=='높')
        difference=abs(rows[0]['key']-rows[1]['key'])
        if difference:
            focus=[rows[0]['project_id']]
            amount=format(difference.normalize(),'f')
            message=f"{rows[0]['project_name']} 쪽이 {amount} {rows[0]['unit']} {gap['order']}아요."
        else:
            message='두 프로젝트에서 확인한 합의값은 같아요.'
    else:message='선택한 프로젝트의 합의값입니다.'
    sources=[];points=[]
    for row in rows:
        ids=[]
        for source in row['sources']:
            existing=next((s for s in sources if s.get('event_id')==source.get('event_id') and s['meeting_id']==source['meeting_id']),None)
            if not existing:
                existing={**source,'id':'S'+str(len(sources)+1),'exact_highlights':source['line_ids']};sources.append(existing)
            ids.append(existing['id'])
        points.append({'project_id':row['project_id'],'project_name':row['project_name'],'text':row['title']+': '+row['value'],'sources':list(dict.fromkeys(ids))})
    context['project_ids']=list(dict.fromkeys(r['project_id'] for r in rows))
    context['project_id']=focus[0] if len(focus)==1 else context['project_ids'][0] if len(context['project_ids'])==1 else None
    context['value_references']=[{'project_id':r['project_id'],'title':r['title'],'time_scope':r['time_scope']} for r in rows]
    return context,{'kind':'documents','mode':mode,'answerable':True,'message':message,'points':points,'sources':sources,
                    'result_project_ids':focus or context['project_ids'],'focus_project_ids':focus,
                    'notice':'대화에서 언급한 대상의 등록 기록과 원문을 다시 대조했습니다. 요청·보류를 합의값으로 취급하지 않습니다.'}
