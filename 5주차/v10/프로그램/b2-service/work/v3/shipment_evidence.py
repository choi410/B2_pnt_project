"""Find dated shipment mentions in registered minutes without totaling them."""
from calendar import monthrange
from datetime import date
import re

from work.v17 import questions
from work.v17.evidence_text import content_line
from work.v17.retrieval import document_lines
from work.v3 import question_policy as policy
from work.v3.query_intent import RELATIVE_PERIOD, equipment_units, label_pattern, leading_aliases, relative_period
from work.v3.topic_search import source_for


EVENT_DATE = re.compile(
    r'(?<!\d)(20\d{2})(?:\s*년(?:\s*(\d{1,2})\s*월(?:\s*(\d{1,2})\s*일)?)?'
    r'|[-./](\d{1,2})[-./](\d{1,2})(?!\d))')
COMPLETED = re.compile(
    r'(?:출고|출하|납품|선적|인도)(?:를)?\s*(?:완료(?:했|하였|됐|되었|함)?|했|하였|함|됐|되었)'
    r'|(?:발송|인계)(?:을|를)?\s*(?:했|하였|함|완료)|보냈|보내\s*줬')
UNVERIFIED = re.compile(r'예정|계획|목표|검토|추정|가정|취소|미완료|미출고|미납품|못\s*했|않았|않음|아니|여부|대비|[?？]')
DISPATCH = r'나갔(?:어|나요|습니까)|나간|보냈(?:어|나요|습니까)|보낸|출(?:하|고)\s*(?:완료\s*)?(?:했(?:어|나요|습니까)|된|한)'
DISPATCH_COUNT = re.compile(
    rf'(?:몇\s*(?:대|기)(?![가-힣])\s*(?:나\s*)?(?:{DISPATCH})|'
    rf'(?:{DISPATCH})[^.?!\n]{{0,35}}?몇\s*(?:대|기)(?:야|예요|인가요|였어)?(?=$|[?!.\s])|'
    r'(?:실제\s*)?(?:출고|출하)\s*(?:완료\s*)?(?:대수|수량)(?:는|은|이|가|를)?\s*'
    r'(?:얼마(?:야|였어|인가요)|알려\s*(?:줘|주세요)|확인해\s*(?:줘|주세요))?[?!.\s]*$)'
)
EQUIPMENT_TYPE = re.compile(
    r'슬리터|롤\s*프레스|코팅\s*(?:기|라인)|코터|셀\s*히터|건조기|포장기|검사기', re.I
)
GENERIC_EQUIPMENT_TYPE = re.compile(r'[가-힣A-Za-z0-9-]{2,18}\s+(?:설비|장비|기계)')
SELECTED_SCHEDULE = re.compile(
    r'(?:(?:이|그|해당|현재\s*선택한)\s*(?:설비|장비|프로젝트|건)(?:는|은|이|가|의)?\s*)'
    r'(?P<field>납품(?:\s*일)?|납기(?:일)?|출고(?:\s*일)?|출하(?:\s*일)?)'
    r'(?:\s*일정)?(?:은|는|이|가)?\s*'
    r'(?:언제(?:야|예요|인가요|냐|였어|죠)?|알려\s*(?:줘|주세요))[?!.\s]*'
)
SCHEDULE_STATUS = re.compile(r'미정|미확정|보류|취소|철회|연기|재검토|재협의|변경|않')
SHIPMENT_MODES = ('shipment_total_unavailable','recorded_shipment_date','shipment_period_comparison')
PERIOD = (RELATIVE_PERIOD + r'|20\d{2}(?:\s*년(?:\s*\d{1,2}\s*월(?:\s*\d{1,2}\s*일)?)?'
          r'|[-./]\d{1,2}(?:[-./]\d{1,2})?)|\d{1,2}\s*월(?:\s*\d{1,2}\s*일)?')
FOLLOWUP_PREFIX = r'\s*(?:(?:그럼|그러면|그렇다면|이번에는)\s*)?'
DATE_SUBSET = re.compile(
    FOLLOWUP_PREFIX + r'(?:(?P<subset>[그이]\s*중(?:에(?:서)?)?)\s*)?'
    rf'(?:(?:(?P<period>{PERIOD})|(?P<first>첫\s*번째|앞)|(?P<second>두\s*번째|뒤))'
    r'\s*(?:기간)?(?:에서|의|에|은|는)?\s*)?'
    r'(?:의\s*)?(?:실제로?\s*)?(?:출하|출고)\s*일(?:자)?(?:은|는|이|가)?\s*'
    r'(?:언제(?:야|지|인가요)|(?:알려|보여)\s*(?:줘(?:요)?|주세요))?[?!.\s]*'
)
PROJECT_DISPATCH_DATE = re.compile(
    r'\s*(?:[은는이가]|것도|거도|것은|거는)?\s*'
    r'(?:실제(?:로)?\s*(?:(?:출하|출고)\s*(?:완료\s*)?(?:된|한)\s*날짜(?:가|는)?\s*'
    r'(?:있어|있나요|언제야|언제인가요)|(?:고객사?\s*(?:에|로)\s*)?언제\s*(?:보냈어|보냈나요|출하했어|출고했어))'
    r'|(?:고객사?\s*(?:에|로)\s*)?실제\s*(?:출하|출고)\s*일(?:자)?(?:은|는|이|가)?\s*'
    r'(?:언제야|언제인가요|알려\s*(?:줘|주세요)))[?!\.\s]*'
)
PERIOD_CHANGE = re.compile(
    FOLLOWUP_PREFIX + rf'(?P<period>{PERIOD})'
    r'(?:에는|에도|에|은|는|도)?\s*'
    r'(?:(?:것|거|건|기록)(?:은|는|도|을|를|만)?|몇\s*(?:대|기)(?:였어|야|였나요|예요|지)?|물량(?:은|도)?)?\s*'
    r'(?:(?:같이|함께|다시)\s*)?(?:(?:알려|보여|봐|찾아|확인해)\s*(?:줘(?:요)?|주세요)|볼\s*수\s*있어)?[?!.\s]*'
)
PERIOD_COMPARISON = re.compile(
    FOLLOWUP_PREFIX + rf'(?P<first>{PERIOD})\s*(?:이랑|랑|하고|와|과|대비)\s*'
    rf'(?P<second>{PERIOD})(?:를|을|은|는|의)?\s*'
    r'(?:(?:실제\s*)?(?:출고|출하)\s*(?:량|대수|수량|실적|기록)?(?:을|를|은|는)?\s*)?'
    r'(?:(?:비교|대조)\s*(?:해\s*(?:줘(?:요)?|주세요|줄래|줄\s*수\s*있어)|해|해볼래)|'
    r'(?:같이|함께|나란히)\s*(?:봐|보여)\s*(?:줘(?:요)?|주세요)|(?:얼마나|어떻게)\s*달라(?:졌어|요)?)[?!.\s]*'
)


def date_bounds(match):
    year, month, day = int(match[1]), match[2] or match[4], match[3] or match[5]
    if not month:
        return date(year, 1, 1).isoformat(), date(year, 12, 31).isoformat()
    number = int(month)
    last = monthrange(year, number)[1]
    return (date(year, number, int(day) if day else 1).isoformat(),
            date(year, number, int(day) if day else last).isoformat())


def period_for(question):
    explicit = list(EVENT_DATE.finditer(question))
    relative = relative_period(question)
    # Multiple date expressions need a clearer request before searching.
    if len(explicit) > 1 or explicit and relative:
        return None
    if not explicit:
        return relative
    try:
        start, end = date_bounds(explicit[0])
    except ValueError:
        return None
    return {'start':start, 'end':end}


def portfolio_dispatch(w,c,actor,question,project_id=None,meeting_id=None):
    """A completed shipment quantity request is independent of the selected project."""
    from work.v3.chat_interpreter import shipment_intent_enabled
    from work.v3.conversation_followups import available_projects

    if not shipment_intent_enabled() or meeting_id or not DISPATCH_COUNT.search(question):
        return None
    if equipment_units(question) or re.search(r'예정|계획|목표|제외|빼고|말고|회의록\s*몇|프로젝트\s*몇|비교',question):
        return None
    if project_id:
        w.project(c,project_id,actor)
    projects = available_projects(w,c,actor)
    match = EQUIPMENT_TYPE.search(question) or GENERIC_EQUIPMENT_TYPE.search(question)
    if not match:
        return None
    equipment = re.sub(r'\s+(?:설비|장비|기계)$','',match[0]).strip()
    prefix = question[:match.start()]
    # A registered customer named before the equipment still means their project.
    scoped = [p for p in projects if re.search(label_pattern(p['id']),question,re.I) or
              any(re.search(label_pattern(alias),prefix,re.I) for alias in leading_aliases(p))]
    if scoped or re.search(r'(?:이|그|해당|선택한)\s*(?:프로젝트|장비|설비)',question):
        return None
    ids = [p['id'] for p in projects]
    period = period_for(question)
    dates = list(EVENT_DATE.finditer(question))
    if (len(dates)==2 and re.fullmatch(r'\s*부터\s*',question[dates[0].end():dates[1].start()])
            and re.match(r'\s*까지',question[dates[1].end():])):
        try:
            start, end = date_bounds(dates[0])[0], date_bounds(dates[1])[1]
            if start<=end:
                period={'start':start,'end':end}
        except ValueError:
            period=None
    if not period and not re.search(PERIOD+r'|언제부터|부터|까지',question):
        period = {'start':'2000-01-01','end':w.now()[:10]}
    context,result = answer(w,c,actor,question,equipment,scope_ids=ids,event_period=period)
    context['label'] = '열람 가능한 전체 프로젝트 · 실제 출하'
    context['shipment']['selected_project'] = None
    if not period:
        result['message'] = f'{equipment} 출하 기록을 어느 기간으로 볼까요? 연도나 시작일과 종료일을 알려주세요.'
    else:
        found = result['points']
        if found:
            result['message'] = (f'열람 가능한 전체 프로젝트의 회의록에서 {equipment} 실제 출하 기록을 찾았어요. '
                                 '전체 출하 대수는 출하 실적 자료가 있어야 확인할 수 있어요.')
        else:
            result['message'] = (f'열람 가능한 전체 프로젝트의 회의록에서 {equipment} 실제 출하 근거를 확인하지 못했어요. '
                                 '전체 출하 대수는 출하 실적 자료가 있어야 확인할 수 있어요.')
    return context,result


def selected_schedule(w,c,actor,question,previous,project_id=None,meeting_id=None):
    match = SELECTED_SCHEDULE.fullmatch(question.strip())
    if not match or meeting_id:
        return None
    from work.v3.conversation_followups import available_projects
    from work.v17.retrieval import registered_document

    projects = available_projects(w,c,actor)
    prior = (previous or {}).get('context',{})
    pinned = prior.get('exploration',{}).get('pinned_id')
    active = project_id or pinned or prior.get('project_id')
    if not active and len(projects)==1:
        active = projects[0]['id']
    field = re.sub(r'\s+','',match['field'])
    if not field.endswith('일'):
        field += '일'
    context = {'query':question,'project_ids':[],'time_scope':{},'label':'','subject':field}
    if not active:
        return context,{'kind':'clarification','answerable':False,'message':f'어느 프로젝트의 {field}을 볼까요?',
                        'projects':[{'id':p['id'],'name':p['name']} for p in projects],'points':[],'sources':[]}
    project = w.project(c,active,actor)
    context.update(project_id=active,project_ids=[active],label=f"{project['name']} · {field}")
    from work.v3 import question_scope
    query = f'{field}은 언제야?'
    docs = [doc for m in w.all_records(c,'meeting') if m['project_id']==active and (doc:=registered_document(m))]
    plan = question_scope.plan_question(query,docs)
    result = policy.quick_answer(w,c,[project],actor,query,True,plan)
    if field in ('출고일','출하일') and not (result or {}).get('answerable'):
        result = recorded_dispatch_schedule(project,docs,field[:-1]) or result
        if result is None:
            result = {'kind':'documents','answerable':False,'points':[],'sources':[],
                      'message':f"‘{project['name']}’의 등록 회의록에서 현재 {field}을 확인하지 못했어요."}
    return (context,result) if result is not None else None


def recorded_dispatch_schedule(project, docs, event):
    """Recover an explicitly dated planned dispatch from the latest relevant minutes."""
    planned = re.compile(
        rf'(?P<leading>{event}\s*(?:예정\s*일|일정|계획)(?:[은는이가]|\s*[:：])?\s*)'
        rf'|(?:에|로)\s*{event}\s*(?:할\s*)?(?:예정|계획)'
    )
    matches = []
    blockers = []
    for doc in docs:
        if not doc.get('date'):
            continue
        for line in document_lines(doc):
            if not content_line(line['text']):
                continue
            for clause in re.split(r'(?<=[.!?])\s+|[,;]',line['text']):
                schedule = planned.search(clause)
                if event in clause and SCHEDULE_STATUS.search(clause):
                    blockers.append(doc['date'])
                    continue
                if not schedule:
                    continue
                dates = list(EVENT_DATE.finditer(clause))
                if len(dates)!=1 or not (dates[0][3] or dates[0][5]):
                    continue
                day = dates[0]
                attached = (day.start()==schedule.end() if schedule['leading'] else day.end()==schedule.start())
                if not attached:
                    continue
                try:
                    date_bounds(day)
                except ValueError:
                    continue
                matches.append((doc,line,clause.strip()))
    latest = max((doc['date'] for doc,_,_ in matches),default='')
    if not latest or latest<=max(blockers,default=''):
        return None
    points, sources = [], []
    for doc,line,clause in matches:
        if doc['date']!=latest:
            continue
        sid = f'S{len(sources)+1}'
        source = source_for(doc,project,sid,[line])
        source['exact_highlights'] = [line['id']]
        sources.append(source)
        points.append({'text':clause,'sources':[sid],'project_id':project['id'],
                       'project_name':project['name'],'verification':'source_quote'})
    return {'kind':'documents','mode':'recorded_schedule','answerable':True,
            'message':f"‘{project['name']}’의 회의록에 기록된 {event} 예정 일정이에요.",
            'points':points,'sources':sources}


def period_followup(question):
    return PERIOD_CHANGE.fullmatch(question)


def changed_period(wording, prior):
    if month := re.fullmatch(r'(\d{1,2})\s*월(?:\s*(\d{1,2})\s*일)?',wording):
        year = prior.get('start','')[:4]
        if not year or year!=prior.get('end','')[:4]:
            return None
        day = f' {month[2]}일' if month[2] else ''
        wording = f'{year}년 {month[1]}월{day}'
    elif month := re.fullmatch(r'(20\d{2})[-./](\d{1,2})',wording):
        wording = f'{month[1]}년 {month[2]}월'
    return period_for(wording)


def continue_period(w,c,actor,question,previous,project_id=None,meeting_id=None):
    mode = (previous or {}).get('job',{}).get('result',{}).get('mode')
    if meeting_id or mode not in SHIPMENT_MODES:
        return None
    old = previous.get('context',{})
    prior = old.get('shipment',{})
    if prior.get('awaiting_comparison_period'):
        return None
    match = period_followup(question)
    if not match or prior.get('equipment') is None:
        return None
    period = changed_period(match['period'],prior.get('period',{}))
    # Project IDs come from the prior authorized result and are checked again on read.
    ids = old.get('project_ids',[])
    if project_id and project_id not in ids:
        return None
    return answer(w,c,actor,question,prior['equipment'],project_id,prior,
                  exact_dispatch_date=mode=='recorded_shipment_date' or prior.get('dispatch_only',False),
                  scope_ids=ids,event_period=period)


def in_period(statement, period, *, exact_dispatch_date=False):
    dates = list(EVENT_DATE.finditer(statement))
    if len(dates) != 1:
        return False
    event = COMPLETED.search(statement, dates[0].end())
    if not event or UNVERIFIED.search(statement):
        return False
    if exact_dispatch_date and (not re.search(r'출고|출하',event[0]) or not (dates[0][3] or dates[0][5])):
        return False
    date_tail = statement[dates[0].end():]
    if re.match(r'\s*(?:모델|기종|사양|버전|연식)',date_tail):
        return False
    try:
        start, end = date_bounds(dates[0])
    except ValueError:
        return False
    return period['start'] <= start <= end <= period['end']


def date_followup(w,c,actor,question,previous,project_id=None,meeting_id=None):
    from work.v3.conversation_followups import available_projects
    from work.v3.query_intent import strip_labels

    previous = previous or {}
    old = previous.get('context',{})
    prior = old.get('shipment',{})
    compared = prior.get('comparison_periods',[])
    if meeting_id or prior.get('equipment') is None or not (prior.get('period') or compared):
        return None
    available = available_projects(w,c,actor)
    named = policy.name_matches(available,question)
    wording = strip_labels(question,named)
    match = DATE_SUBSET.fullmatch(wording)
    reply = period_followup(wording) if prior.get('awaiting_comparison_period') else None
    if not (match or reply) or not compared and (not match or not match['subset']):
        return None
    allowed = {p['id'] for p in available}
    ids = [pid for pid in old.get('project_ids',[]) if pid in allowed]
    selected = project_id or (named[0]['id'] if len(named)==1 else prior.get('selected_project') if not named else None)
    if (selected and selected not in ids) or (len(named)>1 and not project_id):
        if compared:
            message = ('앞 비교 범위에 있는 프로젝트를 하나 지정해 주세요.' if ids else
                       '앞서 비교한 프로젝트를 현재 열람할 수 없어요.')
            return date_clarification(old,question,message,ids)
        return None
    if not compared:
        if not selected or any(match[group] for group in ('period','first','second')):
            return None
        return answer(w,c,actor,question,prior['equipment'],selected,prior,exact_dispatch_date=True)

    token = reply['period'] if reply else match['period']
    period = prior.get('period')
    if token:
        # An already selected year disambiguates a bare month. Range checks
        # still use the displayed comparison, so a month outside it stays out.
        reference = [period] if period else compared
        candidates = {(p['start'],p['end']):p for item in reference if (p:=changed_period(token,item))
                      and any(r['start']<=p['start']<=p['end']<=r['end'] for r in compared)}
        period = next(iter(candidates.values())) if len(candidates)==1 else None
    elif match['first'] or match['second']:
        period = compared[int(bool(match['second']))]
    if not period:
        options = ' / '.join(period_label(item) for item in compared)
        return date_clarification(old,question,f'앞에서 비교한 두 기간 중 어느 쪽의 실제 출하일을 볼까요? {options}',
                                  ids,selected)
    context,result = answer(w,c,actor,question,prior['equipment'],selected,prior,
                            exact_dispatch_date=True,scope_ids=ids,event_period=period)
    context['shipment']['comparison_periods'] = compared
    return context,result


def date_clarification(old,question,message,ids,selected=None):
    context = {'query':question,'project_ids':[selected] if selected else ids,
               'label':f'{1 if selected else len(ids)}개 프로젝트',
               'shipment':{**old['shipment'],'awaiting_comparison_period':True}}
    if selected:
        context['shipment']['selected_project'] = selected
    return context,{'kind':'clarification','mode':'recorded_shipment_date','answerable':False,
                    'points':[],'sources':[],'message':message}


def period_label(period):
    return f'{period["start"]} ~ {period["end"]}'


def answer(w, c, actor, question, equipment, project_id=None, prior=None, *,
           exact_dispatch_date=False, scope_ids=None, event_period=None):
    from work.v3.conversation_followups import available_projects

    available = available_projects(w, c, actor)
    named = policy.name_matches(available, question)
    prior = prior or {}
    continuing = bool(prior and period_followup(question))
    if continuing:
        equipment = prior.get('equipment')
    remembered_id = prior.get('selected_project') if continuing else None
    selected_id = project_id or (None if named or policy.is_broad(question) else remembered_id)
    if scope_ids is None:
        selected = [w.project(c, selected_id, actor)] if selected_id else named or available
    else:
        selected = [p for p in available if p['id'] in scope_ids and (not selected_id or p['id']==selected_id)]
    if not selected_id and len(named) == 1:
        selected_id = named[0]['id']
    projects = {p['id']:p for p in selected}
    if selected_id and selected:
        scope = selected[0]['name']
    else:
        scope = f'{len(projects)}개 프로젝트' if scope_ids is not None else '지정 프로젝트' if named else '전체 프로젝트'
    period = event_period if scope_ids is not None else prior.get('period') if exact_dispatch_date else period_for(question)
    origin = prior.get('origin_question') if continuing or exact_dispatch_date else question
    context = {'query':question, 'project_ids':list(projects), 'label':scope,
               'shipment':{'equipment':equipment,'selected_project':selected_id,'origin_question':origin or question}}
    result = policy.shipment_total_unavailable()
    if scope_ids is not None and not projects:
        result['message'] = '앞서 조회한 프로젝트를 현재 열람할 수 없어요.'
        return context, result
    if not period:
        result['message'] += ' 조회할 출고 기간을 확인해 주세요. 예를 들어 작년이나 2025년 7월처럼 물어볼 수 있어요.'
        return context, result
    if equipment is None:
        result['message'] += ' 참고할 근거를 찾으려면 설비 이름이나 종류를 알려 주세요.'
        return context, result
    context['shipment']['period'] = period
    result['notice'] = (
        f"출고 언급 기간 {period['start']}~{period['end']} · 회의일 전체 · "
        f"열람 범위 {len(projects)}개 프로젝트"
    )
    docs = questions.corpus(w, c, projects)
    points, sources = shipment_records(docs,projects,equipment,period,exact_dispatch_date=exact_dispatch_date)
    result['points'], result['sources'] = points, sources
    result['notice'] += f' · 등록 회의록 {len(docs)}건 확인'
    result['notice'] += ' · 원문에 출고 시기와 완료가 함께 적힌 문장만 표시합니다. 반복 기록은 합산하지 않습니다.'
    if points:
        result['message'] = (
            '회의록에서 해당 기간의 출고 완료를 언급한 문장을 찾았어요. '
            '전체 출고 대수는 설비별 실적 자료가 있어야 확인할 수 있어요.'
        )
    else:
        result['message'] += ' 확인한 회의록에서 해당 기간의 출고 완료를 뒷받침하는 문장을 찾지 못했어요.'
    if exact_dispatch_date:
        context.update(project_id=selected_id,subject='실제 출하일')
        result.update(kind='documents',mode='recorded_shipment_date',answerable=bool(points),
                      message='앞서 조회한 출하 기간에 해당하는 실제 출하일이에요.' if points else
                              '앞서 조회한 기간에 실제 출하일이 적힌 회의록을 찾지 못했어요.')
    return context, result


def shipment_records(docs, projects, equipment, period, *, exact_dispatch_date=False, source_offset=0):
    points, sources, seen = [], [], set()
    key = policy.clean(equipment)
    for doc in sorted(docs,key=lambda d:d['date'] or '',reverse=True):
        if len(sources)==6:
            break
        project = projects[doc['project_id']]
        statements = []
        for line in document_lines(doc):
            for statement in re.split(r'\.\s+|\s*[;；。]\s*',line['text']):
                if not in_period(statement, period, exact_dispatch_date=exact_dispatch_date):
                    continue
                normalized = policy.clean(statement)
                if key and key not in normalized:
                    continue
                fingerprint = (project['id'], normalized)
                if fingerprint in seen:
                    continue
                seen.add(fingerprint)
                statements.append((line, statement.strip()))
            if len(statements) >= 6:
                break
        if not statements:
            continue
        sid = 'S'+str(source_offset+len(sources)+1)
        lines = list({line['id']:line for line, _ in statements}.values())
        source = source_for(doc, project, sid, lines)
        source['exact_highlights'] = source['line_ids']
        sources.append(source)
        for _, quote in statements[:6]:
            points.append({'text':quote,'project_id':project['id'],'project_name':project['name'],'sources':[sid]})
    return points, sources


def compare_periods(w,c,actor,question,previous,project_id=None,meeting_id=None):
    from work.v3.conversation_followups import available_projects

    match = PERIOD_COMPARISON.fullmatch(question)
    previous = previous or {}
    mode = previous.get('job',{}).get('result',{}).get('mode')
    if not match or meeting_id or mode not in SHIPMENT_MODES:
        return None
    old = previous.get('context',{})
    prior = old.get('shipment',{})
    equipment = prior.get('equipment')
    ids = old.get('project_ids',[])
    if equipment is None or not ids or (project_id and project_id not in ids):
        return None
    projects = {p['id']:p for p in available_projects(w,c,actor)
                if p['id'] in ids and (not project_id or p['id']==project_id)}
    dispatch_only = mode=='recorded_shipment_date' or prior.get('dispatch_only',False)
    selected_id = next(iter(projects)) if len(projects)==1 else None
    scope = projects[selected_id]['name'] if selected_id else f'{len(projects)}개 프로젝트'
    context = {'query':question,'project_ids':list(projects),'label':scope,
               'shipment':{'equipment':equipment,'selected_project':selected_id,
                           'origin_question':prior.get('origin_question') or question,
                           'dispatch_only':dispatch_only}}
    result = {'kind':'documents','mode':'shipment_period_comparison','answerable':False,
              'points':[],'sources':[]}
    first = changed_period(match['first'],prior.get('period',{}))
    second = changed_period(match['second'],first or prior.get('period',{}))
    if not projects:
        result['message'] = '앞서 조회한 프로젝트를 현재 열람할 수 없어요.'
        return context,result
    if not first or not second or first==second:
        result['message'] = '비교할 두 출하 기간을 확인해 주세요. 예를 들어 “2025년 7월과 8월을 비교해줘”라고 물어보세요.'
        return context,result
    context['shipment']['comparison_periods'] = [first,second]
    docs = questions.corpus(w,c,projects)
    labels = []
    for period in (first,second):
        label = period_label(period)
        points,sources = shipment_records(docs,projects,equipment,period,
                                          exact_dispatch_date=dispatch_only,source_offset=len(result['sources']))
        labels.append(f'{label} · '+('출하 완료 기록 확인' if points else '출하 완료 기록 미확인'))
        for point in points:
            result['points'].append({**point,'text':f'{label}\n{point["text"]}'})
        result['sources'].extend(sources)
    result.update(answerable=bool(result['points']), message='\n'.join(labels)+
                  '\n기간별 전체 출하 대수와 차이는 출하 실적 자료가 있어야 확인할 수 있어요.',
                  notice=f'회의일 전체 · 열람 범위 {len(projects)}개 프로젝트 · 등록 회의록 {len(docs)}건 확인')
    return context,result


def project_dispatch_date(w,c,actor,question,project_id=None,meeting_id=None):
    if meeting_id:
        return None
    from work.v3.conversation_followups import available_projects
    from work.v3.query_intent import strip_labels

    named = policy.name_matches(available_projects(w,c,actor),question)
    if len(named)>1 or not (named or project_id):
        return None
    if named and project_id and named[0]['id']!=project_id:
        return None
    if not PROJECT_DISPATCH_DATE.fullmatch(strip_labels(question,named)):
        return None
    selected = w.project(c,project_id or named[0]['id'],actor)
    period = {'start':'2000-01-01','end':date.today().isoformat()}
    context,result = answer(w,c,actor,question,'',selected['id'],exact_dispatch_date=True,
                            scope_ids=[selected['id']],event_period=period)
    result['message'] = ('등록 회의록에서 확인한 실제 출하일이에요.' if result['answerable']
                         else '등록 회의록에서 실제 출하일을 확인하지 못했어요.')
    result['notice'] = '등록 회의록에서 출하 완료와 날짜가 함께 명시된 원문을 확인했어요.'
    return context,result
