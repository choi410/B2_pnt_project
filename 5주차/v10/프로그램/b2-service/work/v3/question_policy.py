"""V3 question scope and source-backed fast answers; no approval is invented."""
import re
from fastapi import HTTPException
from work.v17.retrieval import registered_document, document_lines
from work.v17.evidence_text import MEASUREMENT, MEASUREMENT_TERM, content_line, measurement_key, measurement_matches
from work.v3.question_scope import plan_question, in_scope, value_subject, without_project
from work.v3.query_intent import metadata_plan, normalize, uncertain_project, unresolved_metadata, leading_aliases, label_pattern, name_key, unit_quantity, equipment_units, leading_unit_reference, ATTRIBUTE, strip_labels
from work.v3.metadata_questions import answer as metadata_answer, query_scope as metadata_scope
from work.v3.answer_meaning import validate_meaning, completion_answer, numbers
from work.v3.topic_search import discussion_subject, search as search_meetings, source_for
from work.v3 import project_records


def clean(text):
    return re.sub(r'[^가-힣a-z0-9]', '', normalize(text))


def shipment_total_answer(question):
    """A count of dispatched units needs shipment records, not project names."""
    q = clean(question)
    quantity = re.search(r'몇대(?!상)|대수|총수량', q)
    shipment = re.search(r'출하|출고|납품|선적|나갔|나간', q)
    if not quantity or not shipment:
        return None
    if re.search(r'회의록|프로젝트수|프로젝트는몇|회의몇|왜|예정|계획|요청', q):
        return None
    if shipment[0] in ('나갔','나간') and not re.search(r'설비|장비|기계|슬리터|롤프레스|코팅라인', q):
        return None
    return shipment_total_unavailable()


def shipment_total_unavailable():
    return {
        'kind':'clarification', 'mode':'shipment_total_unavailable', 'answerable':False,
        'message':'실제로 출고·납품된 설비 대수를 계산하려면 설비별 실적 자료가 필요해요. '
                  '이 회의록 서비스에서는 해당 실적을 집계할 수 없어요. '
                  '프로젝트를 알려주시면 회의록에 기록된 출하일이나 납품일을 확인할 수 있어요.',
        'points':[], 'sources':[],
    }


def project_lookup(question):
    q=clean(question)
    if project_order_question(question):return True
    # Content questions containing 'project' still go through source retrieval.
    return '프로젝트' in q and not any(x in q for x in ('회의','변경','납기','납품','사양','속도','보류','철회','요구','일정')) and any(x in q for x in ('찾','검색','목록','열어','보여','어떤','무슨'))


CUSTOMER_BEFORE_EQUIPMENT = re.compile(
    r'(?<![\w-])(?P<name>[가-힣a-z0-9-]{2,}(?:전지|배터리|에너지|모빌리티|테크|전자|산업|셀))'
    r'(?:의|에서)?\s+(?:프로젝트\s+)?(?:전극\s+)?(?P<equipment>[가-힣a-z0-9-]+)', re.I)
GENERIC_EQUIPMENT_PREFIXES = {'이차전지','2차전지','일차전지','1차전지','연료전지','태양전지',
                              '전고체전지','고체전지','리튬전지','리튬이온전지','리튬이온배터리',
                              '전고체배터리','차세대전지','차세대배터리','파우치셀','원통형셀','각형셀','배터리셀'}


def unknown_customer(projects, question):
    """Do not substitute a shared machine name for an explicitly named customer."""
    mentions = list(CUSTOMER_BEFORE_EQUIPMENT.finditer(normalize(question)))
    if not mentions:
        return None
    equipment = {word for p in projects for word in normalize(p['name']).split()[1:]
                 if len(word) >= 2 and not equipment_units(word)}
    for match in mentions:
        name = match['name']
        if name in GENERIC_EQUIPMENT_PREFIXES or not any(
                re.match(label_pattern(word), match['equipment']) for word in equipment):
            continue
        if not any(name in leading_aliases(p) or name in normalize(p['name']).split() for p in projects):
            return name
    return None


def customer_clarification(projects, question):
    name = unknown_customer(projects, question)
    if name:
        return {'kind':'clarification', 'mode':'unknown_customer', 'answerable':False,
                'message':f'‘{name}’에 해당하는 프로젝트를 찾지 못했어요. 프로젝트명이나 코드를 확인해 주세요.',
                'projects':[], 'points':[], 'sources':[]}


def name_matches(projects,question):
    if unknown_customer(projects, question):
        return []
    q=name_key(question)
    units=equipment_units(question)
    unit_projects=[p for p in projects if units & equipment_units(p['name'])] if units else projects
    def matches_name(p):
        key=name_key(p.get('name',''))
        if not key or re.fullmatch(r'[0-9]+호기',key):return False
        # Short/Latin/numeric labels need boundaries (A is not part of AI,
        # and project 11 is not a date such as 2026-11-25).
        if key.isascii() or len(key)<2:
            return bool(re.search(label_pattern(normalize(p['name'])),normalize(question)))
        return key in q
    exact=[p for p in projects if matches_name(p) or p.get('id') and re.search(r'(?<![\w-])'+re.escape(p['id'])+r'(?![\w-])',question,re.I)]
    if exact:return exact
    # A customer shorthand is stronger than a generic equipment noun. Preserve
    # all matching customer projects so the caller can clarify ambiguity.
    named=[p for p in projects if any(re.search(label_pattern(a),normalize(question)) for a in leading_aliases(p))]
    if named:return [p for p in named if p in unit_projects]
    counting_units=unit_quantity(question)
    ignored={'프로젝트','전극','제작','장비','신규','설계','라인','설비','목록','리스트','회의록','호기'}
    matches=[]
    equipment_mentioned=False
    for p in projects:
        words=[name_key(x) for x in re.split(r'[\s·_()/-]+',p['name'])]
        words=[x for x in words if len(x)>=2 and x not in ignored and not re.fullmatch(r'\d+호기?',x)]
        # A short equipment word inside an attribute is not a project reference
        # (코팅 폭 must not select an unrelated 코팅 설비 project). Complete
        # names/codes and customer aliases above retain their stronger meaning.
        hits=[x for x in words if (bool(re.search(label_pattern(x),normalize(question))) if x.isascii()
              else x in name_key(re.sub(ATTRIBUTE,
              lambda m:' ' if len(clean(m[0]))>len(x) else m[0],normalize(question),flags=re.I)))]
        equipment_mentioned=equipment_mentioned or bool(hits)
        # In a unit count, a standalone equipment word identifies what to
        # count. It does not identify a project merely because it occurs in a name.
        if hits and p in unit_projects and (not counting_units or units):
            matches.append((p,sum(len(x) for x in hits)))
    if not matches:return unit_projects if units and leading_unit_reference(question) and not equipment_mentioned else []
    best=max(score for _,score in matches)
    return [p for p,score in matches if score==best]


def scope_projects(w,c,pid,actor,question=''):
    if pid:return [w.project(c,pid,actor)]
    ps=[p for p in w.all_records(c,'project') if not p.get('deleted_at') and actor['id'] in p['members']]
    if (record_plan:=project_records.intent(question)) and record_plan['mode']=='project_usage':return ps
    intent=metadata_plan(question,ps)
    if not ps:
        if intent and intent['entity']=='project':return []
        raise HTTPException(422,'조회할 수 있는 프로젝트가 없습니다.')
    if intent and intent['entity']=='project' and intent['operation'] in ('rank','count') and not name_matches(ps,question):return ps
    return name_matches(ps,question) or ps


def is_broad(question):
    q=clean(question)
    return any(x in q for x in ('전체','모든','각프로젝트','프로젝트별','비교','목록','각각'))


def project_order_question(question):
    """A request to identify a project by order, not its specifications or contents."""
    intent=metadata_plan(question)
    if intent and intent['entity']=='project' and intent['operation']=='rank':
        return {'direction':intent['direction'],'basis':intent['basis']}
    return None


def ordered_projects(w,c,projects,question):
    intent=metadata_plan(question,projects)
    return metadata_answer(w,c,projects,intent,{}) if intent and intent['entity']=='project' else None


def meeting_lookup_order(question,projects=()):
    intent=metadata_plan(question,projects)
    return intent['basis'] if intent and intent['entity']=='meeting' and intent['operation']=='rank' and not intent['per_project'] else None


def latest_meetings(w,c,projects,question,plan):
    intent=metadata_plan(question,projects)
    return metadata_answer(w,c,projects,intent,plan or {}) if intent and intent['entity']=='meeting' else None


def topic_matches(topics,question,projects=()):
    for subject in dict.fromkeys((value_subject(question),value_subject(question,projects))):
        if not subject:continue
        named=[t for t in topics if clean(t['title'])==subject]
        if not named:
            # A complete, explicitly asked attribute may omit its equipment prefix
            # (e.g. 장비 납품일 -> 납품일). Never match a shared prefix such as 장비,
            # expand a category, or infer an alias from arbitrary words in a question.
            named=[t for t in topics if len(subject)>=3 and clean(t['title']).endswith(subject)]
        if named:return named if len(named)==1 else []
    return []


def event_source(e,m,p):
    if not m or m.get('deleted_at') or m.get('analysis_stale') or e.get('superseded_by_revision') or e.get('review_state')=='제외' or e.get('source_revision')!=m['revision']:return None
    doc=registered_document(m)
    if not doc or doc['revision']!=e.get('source_revision'):return None
    lines={l['id']:l['text'] for l in document_lines(doc)}
    refs=[r for r in e.get('evidence',[]) if r in lines]
    if not refs:return None
    return {k:v for k,v in doc.items() if k!='body'}|{'project_name':p['name'],'line_ids':refs,'text':'\n'.join(lines[r] for r in refs),'event_id':e['id'],'score':1.0}


def held_items(w,c,projects,question):
    pattern=r'(?:최근|현재|지금)?(?:회의(?:에서|의)?)?보류(?:된)?(?:변경)?(?:사항|항목|내용|목록)(?:은|는|이|가|을|를)?(?:뭐야|무엇인가요|알려줘|보여줘|모아줘|모아서보여줘|모아주세요)?'
    if not any(re.fullmatch(pattern,q) for q in (clean(question),without_project(question,projects))):return None
    ps={p['id']:p for p in projects};ms={m['id']:m for m in w.all_records(c,'meeting') if m['project_id'] in ps}
    groups={}
    for e in w.all_records(c,'change_event'):
        if e['project_id'] not in ps:continue
        s=event_source(e,ms.get(e['meeting_id']),ps[e['project_id']])
        if s:groups.setdefault((e['project_id'],e['category'],clean(e['title'])),[]).append((e,s))
    documented={m['project_id'] for m in ms.values() if registered_document(m)}
    if documented-{key[0] for key in groups}:return None
    points=[];sources=[]
    for records in groups.values():
        latest=max(e.get('effective_date') or s['date'] for e,s in records)
        held={}
        for e,s in records:
            if (e.get('effective_date') or s['date'])!=latest:continue
            # Quote an explicit held statement; do not repeat a possibly wrong
            # AI state label (e.g. a withdrawn cover request classified as hold).
            clauses=re.split(r'[.!?]\s+|\n',s['text'])
            quote=next((x.strip() for x in clauses if re.search(r'보류했|보류하였|보류한다|보류함|보류하기로',x)),None)
            if not quote:continue
            sid='S'+str(len(sources)+1);sources.append(dict(s,id=sid))
            numeric=tuple(re.findall(r'\d+(?:\.\d+)?',quote))
            identity=numeric or clean(quote)
            if identity in held:
                held[identity]['sources'].append(sid)
                if len(quote)>len(held[identity]['quote']):held[identity]['quote']=quote
            else:held[identity]={'quote':quote,'title':e['title'],'project_id':e['project_id'],'project_name':ps[e['project_id']]['name'],'sources':[sid]}
        for item in held.values():
            quote=item.pop('quote');title=item.pop('title');item['text']=(title+': ' if title not in quote else '')+quote;points.append(item)
    if not points:return None
    return {'kind':'documents','mode':'baseline','answerable':True,'points':points,'sources':sources,'message':'','notice':'변경 항목별 최신 기록에서 보류가 명시된 원문을 모았습니다. 등록되지 않은 후속 결정은 포함하지 않습니다.'}


def recorded_agreements(w,c,projects,question,plan=None):
    ps={p['id']:p for p in projects}
    meetings={m['id']:m for m in w.all_records(c,'meeting') if m['project_id'] in ps}
    docs=[d for m in meetings.values() if (d:=registered_document(m))]
    plan=plan or plan_question(question,docs)
    if plan['mode'] not in ('current','as_of'):return None
    events=[e for e in w.all_records(c,'change_event') if e['project_id'] in ps]
    # V3 groups events directly; old imports may have no change_topic record.
    key=lambda e:(e['project_id'],e['category'],clean(e['title']))
    topics=topic_matches(list({key(e):{'id':key(e),'project_id':e['project_id'],'category':e['category'],'title':e['title']} for e in events}.values()),plan['value_question'],projects)
    if not topics:return None  # Unknown subject: search the documents, not a fake empty ledger.
    sources=[];points=[];verified_values=[]
    def source(e):
        return event_source(e,meetings.get(e.get('meeting_id')),ps[e['project_id']])
    def add(s):
        existing=next((x for x in sources if x['event_id']==s['event_id']),None)
        if existing:return existing['id']
        sid='S'+str(len(sources)+1);sources.append(dict(s,id=sid));return sid
    for t in sorted(topics,key=lambda t:(t['project_id'],t['title'])):
        related=[e for e in events if key(e)==t['id'] and not e.get('superseded_by_revision') and e.get('review_state')!='제외'
                 and (m:=meetings.get(e.get('meeting_id'))) and not m.get('deleted_at') and in_scope(m,plan)]
        valid=[(e,s) for e in related if (s:=source(e))]
        if len(valid)!=len(related):return None
        # effective_date has not been established as a business-effective date.
        # Divergent dates require source reading, not a silently shifted baseline.
        if any(e.get('effective_date') and e['effective_date']!=s['date'] for e,s in valid):return None
        # Keep model extraction distinct from approval, and require agreement
        # language in the source rather than trusting the classification alone.
        accepted=[]
        for e,s in valid:
            value=e.get('after','').strip()
            measured=MEASUREMENT_TERM.match(value)
            scalar=measured or re.match(r'20\d{2}-\d{2}-\d{2}',value)
            if scalar:value=scalar[0]
            clauses=re.split(r'[.!?]\s+|\n',s['text'])
            for clause in clauses:
                if re.search(r'보류|미정|철회|(?:합의|확정|승인)(?:하지\s*않|되지\s*않|하지\s*못|되지\s*못)|확정.{0,5}아니',clause):continue
                matches=(measurement_matches(clause,measurement_key(measured)) if measured
                         else clean(value) and clean(value) in clean(clause))
                if matches and re.search(r'합의했|합의하였|합의한다|합의함|합의했습니다|확정했|확정하였|확정함|승인했|하기로\s*했|유지한다|유지하기로',clause):
                    if e.get('business_state')!='확정':return None
                    accepted.append((dict(e,after=value),s));break
        if not accepted:continue
        latest_date=max(s['date'] for e,s in accepted)
        accepted_ids={e['id'] for e,s in accepted}
        if any(e.get('business_state')=='확정' and s['date']>=latest_date and e['id'] not in accepted_ids for e,s in valid):
            return None  # A newer agreement could not be verified: retrieve its source.
        current=[(e,s) for e,s in accepted if s['date']==latest_date]
        values=list(dict.fromkeys(e['after'] for e,s in current))
        if len(topics)==1 and all(MEASUREMENT_TERM.fullmatch(value) for value in values):
            reconciled=unlisted_measurement(
                ps[t['project_id']],docs,t['title'],plan,valid,current[0][1],
                values[0] if len(values)==1 else '')
            if reconciled is not None:return reconciled
        later=[(e,s) for e,s in valid if s['date']>=latest_date and e['id'] not in {x['id'] for x,_ in current}]
        # A later withdrawal/hold may revoke the agreement itself. Only keep
        # a fast value when every later record explicitly preserves that value.
        # Otherwise let the source reader show the qualification or conflict.
        if later:
            if len(values)!=1:return None
            for e,s in later:
                preserved=any(clean(values[0]) in clean(clause) and re.search(r'유지한다|유지하기로|유지했',clause)
                              and not re.search(r'않|못|아니|무효|취소',clause)
                              for clause in re.split(r'[.!?]\s+|\n',s['text']))
                doc=registered_document(meetings[e['meeting_id']])
                pending_only=e.get('business_state')=='요청' and re.search(r'요청|제안',s['text']) and (
                    re.search(r'(?:합의|승인)(?:하지\s*않|되지\s*않)',s['text']) or
                    (re.search(r'(?:합의|승인)(?:을|를)\s*보류',s['text'])
                     and clean(e['after']) in clean(s['text']) and numbers(e['after'])<=numbers(s['text']))
                    or any(other['business_state']=='보류' and other['meeting_id']==e['meeting_id']
                           and clean(other['after'])==clean(e['after'])
                           and re.search(r'보류했|보류하였|보류함|보류됐',hold['text'])
                           and clean(e['after']) in clean(hold['text'])
                           and any(clean(values[0]) in clean(clause) and re.search(r'유지한다|유지하기로|유지했',clause)
                                   and not re.search(r'않|못|아니|무효|취소',clause)
                                   for clause in re.split(r'[.!?]\s+|\n',hold['text']))
                           for other,hold in later)
                ) and not re.search(r'철회|취소|무효|(?:기존|종전|이전).{0,25}보류',doc['body'])
                if not (preserved or pending_only):return None
        citations=[add(s) for e,s in current]
        if len(values)>1:
            text=t['title']+': 같은 날짜의 회의록에 서로 다른 합의값('+ ' / '.join(values)+')이 기록되어 있습니다. 원문 확인이 필요합니다.'
        else:
            text=t['title']+': '+values[0]+' (회의록에 기록된 합의)'
            if later:
                e,s=max(later,key=lambda x:(x[1]['date'],x[0]['business_state']=='보류'))
                citations.extend(add(source) for _,source in later)
                if (e.get('business_state')=='요청' and e['after'].strip() and clean(e['after']) in clean(s['text'])
                        and numbers(e['after'])<=numbers(s['text']) and re.search(r'승인(?:을|를)\s*보류했다',s['text'])):
                    text+=f" 이후 {e['after'].strip()} 요청의 승인이 보류됐으며, 새 합의는 확인되지 않았습니다."
                else:
                    text+=' 이후 '+(e.get('business_state') or '후속')+' 기록이 있으며, 새로운 합의값으로 바꾸지 않았습니다.'
        points.append({'text':text,'project_id':t['project_id'],'project_name':ps[t['project_id']]['name'],'sources':list(dict.fromkeys(citations))})
        if len(values)==1:
            verified_values.append({'project_id':t['project_id'],'title':t['title'],'value':values[0],
                                    'since':latest_date,'sources':list(dict.fromkeys(citations))})
    if not points:return None  # Let the model explain pending/unknown values from sources.
    return {'kind':'documents','mode':'baseline','answerable':True,'points':points,'sources':sources,'values':verified_values,'message':'','notice':(plan['notice']+' ' if plan['notice'] else '')+'등록된 회의록의 합의 표현과 변경 기록을 대조한 결과입니다. 별도의 사람 승인 여부를 뜻하지 않습니다.','searched_projects':len(projects),'searched_meetings':len({s['meeting_id'] for s in sources})}


_MEASUREMENT_AGREEMENT = re.compile(
    rf'(?:[A-Z]{{1,2}}\d+:\s*)?(?:[-*•]\s*)?(?P<field>[가-힣A-Za-z0-9][가-힣A-Za-z0-9 /·_-]{{1,55}}?)'
    rf'(?:[은는이가을를]\s+|\s*[:：]\s*|\s+)(?P<amount>{MEASUREMENT})\s*(?:으로|로)\s*'
    r'(?:합의|확정|결정)(?:했(?:다|습니다)|하였(?:다|습니다)|되었(?:다|습니다)|됐(?:다|습니다)|함|됨)[.。]?$', re.I)
_MEASUREMENT_STATE = re.compile(
    r'합의|확정(?:했|됐|되었|함|됨)|결정(?:했|됐|되었|함|됨)|승인|유지|보류|철회|취소|무효|요청|제안|미정'
    r'|변경(?:했|됐|되었|함|됨)')
_RETENTION = re.compile(r'(?:기존|종전|이전)\s*(?:합의|기준)(?:대로|을|를)?\s*유지(?:한다|했다|함)[.。]?$')
_OTHER_DECISION = re.compile(r'미정|보류|철회|취소|무효|(?:않|못|아니)|(?:확정|결정|변경|승인)(?:했|됐|되었|함|됨)')
_DIRECT_REVOCATION = re.compile(
    rf'(?:기존\s+)?(?P<field>[가-힣A-Za-z0-9 /·_-]{{2,56}}?)\s+(?:{MEASUREMENT}\s+)?'
    r'합의(?:는|를|가|을)?\s*(?:취소|철회)(?:했다|됐다|되었다|함|됨)[.。]?$',re.I)
_DIRECT_REQUEST = re.compile(
    rf'(?:[A-Z]{{1,2}}\d+:\s*)?(?:(?:고객(?:사)?|발주처|협력사)(?:은|는|이|가)\s+)?'
    rf'(?P<field>[가-힣A-Za-z][가-힣A-Za-z0-9 /·_-]{{1,55}}?)'
    rf'(?:[은는이가을를]\s+|\s+){MEASUREMENT}\s*(?:을|를|으로|로)\s*'
    r'(?:(?:변경해|조정해|올려|내려|높여|낮춰|맞춰)\s*달라고\s*)?(?:요청|제안)했다[.。]?$',re.I)


def document_measurement(project, docs, subject, plan, *, show_conflict=False):
    """Use the registered original even when change extraction has no value yet."""
    if len(subject)<2:
        return None
    mentions = [(doc,line) for doc in docs for line in document_lines(doc)
                if content_line(line['text']) and subject in clean(line['text'])]
    if not mentions or any(not doc.get('date') for doc,_ in mentions):
        return None
    latest = max(doc['date'] for doc,_ in mentions)
    checked = {}
    for doc,line in mentions:
        if doc['date']!=latest:
            continue
        match = _MEASUREMENT_AGREEMENT.fullmatch(line['text'])
        if not match or clean(match['field'])!=subject:
            return None
        checked.setdefault(measurement_key(match),(doc,line,match))
    if len(checked)>1:
        if not show_conflict:
            return None
        return measurement_review(project,docs,plan,
            [(doc,line) for doc,line,_ in checked.values()],
            '같은 날 회의록에 서로 다른 합의값이 기록되어 있어요. 어느 값이 유효한지 원문을 확인해 주세요.')
    if not checked:
        return None
    doc,line,match = next(iter(checked.values()))
    title,value = match.group('field','amount')
    source = source_for(doc,project,'S1',[line],plan)
    source['exact_highlights'] = source['line_ids']
    point = {'text':f'{title}: {value} (회의록에 기록된 합의)','project_id':project['id'],
             'project_name':project['name'],'sources':['S1']}
    return {'kind':'documents','mode':'recorded_measurement','answerable':True,'message':'','points':[point],
            'sources':[source],'values':[{'project_id':project['id'],'title':title,'value':value,
                                          'since':latest,'sources':['S1']}],
            'notice':((plan.get('notice') or '')+' 등록 회의록에 명시된 합의값입니다.').strip(),
            'searched_meetings':len(docs),'searched_projects':1}


def measurement_review(project, docs, plan, rows, message):
    sources = []
    points = []
    for doc,line in rows[:4]:
        sid = f'S{len(sources)+1}'
        source = source_for(doc,project,sid,[line],plan)
        sources.append({**source,'exact_highlights':source['line_ids']})
        points.append({'text':f"{doc.get('date') or '회의일 미정'} · {line['text']}",
                       'project_id':project['id'],'project_name':project['name'],'sources':[sid]})
    return {'kind':'documents','mode':'recorded_measurement','answerable':True,'message':message,
            'points':points,'sources':sources,'values':[],
            'notice':((plan.get('notice') or '')+' 등록 회의록을 대조한 결과입니다.').strip(),
            'searched_meetings':len(docs),'searched_projects':1}


def confirms_existing_measurement(text,subject,amount,in_agreement_meeting):
    """Ignore a clear reaffirmation or the matching request in the agreement's own minutes."""
    if amount is None or _OTHER_DECISION.search(text):
        return False
    for match in MEASUREMENT_TERM.finditer(text):
        if measurement_key(match)!=amount:
            continue
        prefix=clean(re.sub(MEASUREMENT+r'\s*에서\s*$', '', text[:match.start()],flags=re.I))
        if not prefix.endswith(tuple(subject+particle for particle in ('','은','는','이','가','을','를'))):
            continue
        suffix=text[match.end():]
        if _RETENTION.search(suffix) and all(measurement_key(m)==amount for m in MEASUREMENT_TERM.finditer(text)):
            return True
        if in_agreement_meeting and re.match(r'(?:로|으로).{0,28}(?:요청|제안)했다',suffix) and '합의' not in suffix:
            return True
    return False


def unlisted_measurement(project, docs, title, plan, valid, agreement, value):
    """A cited ledger row cannot settle an equally recent or newer original."""
    subject = clean(title)
    amount = measurement_key(MEASUREMENT_TERM.fullmatch(value)) if value else None
    docs = [d for d in docs if d['project_id']==project['id'] and in_scope(d,plan)]
    tracked = {(s['meeting_id'],lid) for _,s in valid for lid in s['line_ids']}
    pending = [(doc,line) for doc in docs if not doc.get('date') or doc['date']>=agreement['date']
               for line in document_lines(doc) if (doc['meeting_id'],line['id']) not in tracked
               and content_line(line['text']) and subject in clean(line['text']) and _MEASUREMENT_STATE.search(line['text'])
               and not confirms_existing_measurement(line['text'],subject,amount,doc['meeting_id']==agreement['meeting_id'])]
    if not pending:
        return None
    if all(doc.get('date') for doc,_ in pending):
        if result := document_measurement(project,docs,subject,plan,show_conflict=True):
            return result
    day = max((doc.get('date') or '') for doc,_ in pending)
    latest = [(doc,line) for doc,line in pending if not doc.get('date') or doc['date']==day]
    message = '변경이력에 없는 후속 기록이 있어 현재 합의값을 단정하기 어려워요. 원문을 함께 확인해 주세요.'
    request_only = (day>agreement['date'] and len(latest)==1 and latest[0][0].get('date')
                    and (request:=_DIRECT_REQUEST.fullmatch(latest[0][1]['text']))
                    and clean(request['field'])==subject)
    if day>agreement['date'] and len(latest)==1 and latest[0][0].get('date'):
        line = latest[0][1]['text']
        revocation = _DIRECT_REVOCATION.fullmatch(line)
        if revocation and clean(revocation['field'])==subject:
            message = '이전 합의를 취소하거나 철회한 기록이 있어요. 새 합의값은 확인되지 않았어요.'
    original = next((d for d in docs if d['meeting_id']==agreement['meeting_id']),None)
    prior = [(original,line) for line in document_lines(original) if line['id'] in agreement['line_ids']] if original else []
    previous_safe = (request_only and value and prior and len(pending)==1 and not any(
        s['date']>=agreement['date'] and s['event_id']!=agreement['event_id'] for _,s in valid))
    if request_only:
        message = (f'마지막으로 확인된 {title} 합의값은 {value}이에요. ' if previous_safe else '')
        message += '더 최근 회의록에는 새 값의 요청이 있어요. 이후 합의는 확인되지 않았어요.'
    earlier = sorted((row for row in pending if row not in latest),key=lambda row:row[0]['date'],reverse=True)
    result = measurement_review(project,docs,plan,[*latest,*earlier,*prior],message)
    if previous_safe:
        result['values']=[{'project_id':project['id'],'title':title,'value':value,
                           'since':agreement['date'],
                           'sources':[s['id'] for s in result['sources'] if s['meeting_id']==agreement['meeting_id']]}]
    return result


def quick_answer(w,c,projects,actor,question,explicit_scope,plan=None,*,shipment_checked=False):
    question=normalize(question)
    if missing := customer_clarification(projects, question):
        return missing
    if (record_plan:=project_records.intent(question)) and not (plan or {}).get('meeting_ids'):
        available=projects if explicit_scope else scope_projects(w,c,None,actor)
        pid=projects[0]['id'] if explicit_scope and len(projects)==1 else None
        return project_records.answer(w,c,actor,question,record_plan,available,pid)[1]
    if not shipment_checked and (shipment_total := shipment_total_answer(question)):
        return shipment_total
    named=name_matches(projects,question)
    if explicit_scope and equipment_units(question) and not named:
        return {'kind':'clarification','answerable':False,'message':'선택한 프로젝트에서 해당 호기를 확인하지 못했어요.',
                'projects':[],'points':[],'sources':[]}
    from work.v3.project_facts import owner_filter_people
    if not explicit_scope and not named and not owner_filter_people(w,c,projects,question):
        uncertain=uncertain_project(projects,question)
        if uncertain is not None:
            return {'kind':'clarification','answerable':False,'message':'프로젝트 이름을 확인해 주세요. 아래 프로젝트를 말씀하신 건가요?' if uncertain else '일치하는 프로젝트를 찾지 못했습니다. 프로젝트명이나 코드를 확인해 주세요.',
                    'projects':[{'id':p['id'],'name':p['name']} for p in uncertain]}
    if not explicit_scope and len(projects)>1 and named and not is_broad(question):
        return {'kind':'clarification','answerable':False,'message':'해당하는 프로젝트가 여러 개예요. 어느 프로젝트인지 선택해 주세요.','projects':[{'id':p['id'],'name':p['name']} for p in named]}
    intent=metadata_plan(question,projects)
    if intent:
        plan=metadata_scope(w,c,projects,intent,question,plan or {})
        if plan and plan.get('message') and not intent.get('period'):
            return {'kind':'documents','answerable':False,'points':[],'sources':[],'message':plan['message']}
        return metadata_answer(w,c,projects,intent,plan or {})
    if unresolved_metadata(question,projects):
        return {'kind':'clarification','answerable':False,'projects':[],'message':'조회 기준을 조금 더 알려주세요. 예: 최근 생성한 프로젝트, 회의록 개수, 회의록 최신순'}
    if plan and plan.get('message'):
        return {'kind':'documents','answerable':False,'points':[],'sources':[],'message':plan['message']}
    if question=='선택한 회의록 원문 전체 보기' and (plan or {}).get('meeting_ids'):
        from work.v3.topic_search import full_document
        return full_document(w,c,projects,plan)
    if subject:=discussion_subject(question,projects,plan):
        return search_meetings(w,c,projects,question,plan or {},discussion=subject)
    # Resolve bounded current-status lists before synonym expansion turns
    # "변경사항" into a request for the entire historical change sequence.
    if (not plan or plan.get('mode')=='current') and not (plan or {}).get('meeting_ids'):
        held=held_items(w,c,projects,question)
        if held is not None:return held
    from work.v3.topic_overview import search as category_search
    result=category_search(w,c,projects,question,plan or {})
    if result is not None:return result
    from work.v3.content_query import prepare,bind
    docs=[d for m in w.all_records(c,'meeting') if m['project_id'] in {p['id'] for p in projects}
          and (d:=registered_document(m)) and in_scope(d,plan or {})
          and (not (plan or {}).get('meeting_ids') or m['id'] in plan['meeting_ids'])]
    from work.v3.agenda_questions import decision_request, recorded_decisions
    if plan and (plan.get('meeting_ids') or plan.get('mode')=='meeting') and decision_request(strip_labels(question,projects)):
        return recorded_decisions(projects,docs,plan)
    from work.v3.inbound_schedule import answer as inbound_schedule
    inbound=inbound_schedule(question,projects,docs,plan or {})
    if inbound is not None:return inbound
    asked_subject=value_subject((plan or {}).get('value_question',question),projects)
    schedule=re.sub(r'^(?:이|그|해당)(?:설비|장비|프로젝트)(?:의)?','',asked_subject)
    schedule={'납품':'납품일','출하':'출하일','출고':'출고일'}.get(schedule,schedule)
    if len(projects)==1 and schedule in ('납품일','납기일','출하일','출고일'):
        scoped={**(plan or plan_question(question,docs)),'value_question':schedule+'은 언제야?'}
        if schedule!=asked_subject and not scoped.get('meeting_ids'):
            agreed=recorded_agreements(w,c,projects,question,scoped)
            if agreed:return agreed
        if schedule=='출고일' and not any(
                re.search(r'출고',line['text']) for doc in docs for line in document_lines(doc)
                if content_line(line['text'])):
            related=recorded_agreements(w,c,projects,question,{**scoped,'value_question':'출하일은 언제야?'}) if not scoped.get('meeting_ids') else None
            message='해당 프로젝트 회의록에서 출고일을 확인하지 못했어요.'
            if related:
                return {**related,'message':message+' 회의록에 합의된 출하 일정은 아래와 같아요.',
                        'values':[]}
            return {'kind':'documents','mode':'outbound_schedule_unavailable','answerable':False,
                    'message':message,'points':[],'sources':[]}
    content=prepare(question,projects,docs)
    if content['message']:return {'kind':'clarification','answerable':False,'message':content['message'],'projects':[]}
    question=content['question']
    if plan is not None:
        plan.update(bind(plan,content))
        scoped_plans={}
        for p in projects:
            item=prepare(question,[p],[d for d in docs if d['project_id']==p['id']])
            if item['message']:return {'kind':'clarification','answerable':False,'projects':[],'message':p['name']+': '+item['message']}
            scoped_plans[p['id']]=bind(plan,item)
        plan['content_plans']=scoped_plans
        plan['value_question']=prepare(plan.get('value_question',question),projects,docs)['question']
    if content['operation']=='reason':return None
    result=search_meetings(w,c,projects,question,plan or {})
    if result is not None:
        if content['notice']:result['notice']=(result.get('notice','')+' '+content['notice']).strip()
        return result
    # A bounded meeting-wide status question has no attribute search term.
    # Do not discard every source simply because topic coverage is undefined.
    if plan and plan.get('operation')=='decision' and not plan.get('search_terms') and plan.get('mode')=='meeting':
        decisions=recorded_decisions(projects,docs,plan)
        if decisions['answerable']:return decisions
    result=completion_answer(w,c,projects,question,plan or {})
    if result is not None:return result
    if not (plan or {}).get('meeting_ids'):
        result=recorded_agreements(w,c,projects,question,plan)
        if result is not None:return result
    if (len(projects)==1 and content['operation']=='content' and plan
            and plan['mode'] in ('current','as_of','meeting')):
        result=document_measurement(projects[0],docs,asked_subject,plan)
        if result is not None:return result
    from work.v3.answer_meaning import missing_field_in_records
    result=missing_field_in_records(question,projects,docs,plan or {})
    if result is not None:return result
    if plan and plan.get('meeting_ids'):return None
    if not plan or plan['mode']=='current':return held_items(w,c,projects,question)
    return None
