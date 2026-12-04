"""Registered meeting discovery, separate from generated answer passage limits."""
import re
from work.v3.query_intent import strip_labels, metadata_plan
from work.v3.question_scope import in_scope
from work.v17.evidence_text import topic_terms, coverage, content_line, normalized, HEAD
from work.v17.retrieval import registered_document, document_lines


def search_intent(question, projects=()):
    from work.v3.agenda_questions import intent as agenda_intent
    if agenda_intent(question,projects):return None
    if metadata_plan(question,projects):return None
    q=strip_labels(question,projects)
    if not re.search(r'회의록|회의',q) or not re.search(r'찾아|검색|목록|리스트|보여|전부|모든|몇\s*(?:개|건)',q):return None
    if re.search(r'요약|설명|비교|왜|어떻게',q):return None
    terms=topic_terms(q)
    if not terms:return None
    return {'terms':terms,'oldest':not bool(re.search(r'최신순|최근순|내림차순',q))}


_DISCUSSION = re.compile(
    r'(?:(?:그럼|그러면)\s+)?(?:(?:전체|모든)\s*프로젝트(?:에서|의)?\s+)?'
    r'(?P<subject>[가-힣a-z0-9][가-힣a-z0-9 /·_-]{1,55}?)'
    r'(?:은|는|이|가|을|를|의|도)?\s+(?:(?:관련(?:해서|된)?)\s+)?'
    r'(?:얘기|이야기|논의|언급)(?:가|를|\s*(?:하?는|한|했던|된))?\s*'
    r'(?:(?:게|것|기록|적)(?:이|은)?\s*)?'
    r'(?:있(?:어(?:요)?|었어(?:요)?|나요|었나요|는지)|했(?:어(?:요)?|었어(?:요)?|나요)?|나왔(?:어(?:요)?|나요))'
    r'(?:\s*(?:알려|찾아)\s*(?:줘|주세요))?[?!.\s]*',re.I)
_QUALIFIED_LOOKUP = re.compile(
    r'(?<![가-힣])(?:왜|어떻게|언제|얼마|누가|몇\s*번|비교)(?=$|[^가-힣]|인지|였|였는지)'
    r'|(?:변경|수정|취소|철회|합의|확정|결정|보류|요청|미정|완료|담당)\s*$'
    r'|(?:합의|확정|결정|보류|철회)(?:된|한)\s+')
_NO_MENTION = re.compile(r'(?:논의|언급|다루)(?:하|되|지|어)*\s*(?:않|못)|(?:논의|언급)\s*(?:없|안\s*했)')
_DATE_FIELDS = {
    '납품':r'납품\s*(?:일(?:정|자)?|날짜|기한|예정일|목표일)|납기(?:\s*일(?:정|자)?)?',
    '출하':r'출하\s*(?:일(?:정|자)?|날짜|기한|예정일|목표일)',
    '출고':r'출고\s*(?:일(?:정|자)?|날짜|기한|예정일|목표일)',
}
_SCHEDULE_OUTCOME = re.compile(
    r'(?:합의|확정|결정|유지|보류|철회|취소)(?:했|하였|됐|되었|한)?(?:다|습니다|함|됨)$'
    r'|(?:협의|검토)\s*중(?:이다|임)?$|(?:합의|확정|결정)(?:하지|할\s*수)\s*(?:않|없|못)')
_COMPONENT_DATE = re.compile(
    r'(?:부품|부속품|자재|소모품|원자재)(?:의)?\s*(?:예상\s*|별\s*)?$')


def discussion_hits(lines, subject, schedule):
    from work.v3.answer_meaning import clauses

    hits = []
    for line in lines:
        for clause in clauses(line['text']):
            if _NO_MENTION.search(clause):
                continue
            if schedule:
                matched = any(not _COMPONENT_DATE.search(clause[:match.start()])
                              for match in schedule.finditer(clause))
            else:
                matched = subject in normalized(clause)
            if matched:
                hits.append({**line,'snippet':clause})
    if schedule:
        hits.sort(key=lambda hit:bool(_SCHEDULE_OUTCOME.search(hit['snippet'])),reverse=True)
    selected = {}
    for row in hits:
        selected.setdefault(row['id'],row)
        if len(selected)==2:
            break
    return list(selected.values())


def discussion_subject(question, projects=(), plan=None):
    from work.v3.topic_overview import without_date_scope
    q=without_date_scope(strip_labels(question,projects),plan)
    match=_DISCUSSION.fullmatch(q.strip())
    if not match:
        return ''
    subject=match['subject'].strip()
    if not topic_terms(subject) or _QUALIFIED_LOOKUP.search(subject):
        return ''
    return subject


def source_for(doc,project,sid,lines,plan=None):
    return {k:v for k,v in doc.items() if k!='body'}|{'id':sid,'project_name':project['name'],
        'line_ids':[l['id'] for l in lines],'text':'\n'.join(l['text'] for l in lines),'score':1.0,
        **({'query_scope':{k:v for k,v in plan.items() if k!='content_plans'}} if plan else {})}


def full_document(w,c,projects,plan):
    ps={p['id']:p for p in projects};sources=[];items=[]
    for m in w.all_records(c,'meeting'):
        if m['project_id'] not in ps or m['id'] not in plan.get('meeting_ids',[]):continue
        doc=registered_document(m)
        if not doc:continue
        lines=document_lines(doc);sid='S'+str(len(sources)+1);p=ps[doc['project_id']]
        source=source_for(doc,p,sid,lines,plan);source['exact_highlights']=[];sources.append(source)
        items.append({'source_id':sid,'title':doc['title'],'date':doc.get('date',''),'project_name':p['name'],
                      'project_id':p['id'],'snippet':'원문에서 보기를 누르면 회의록 전체 내용을 확인할 수 있습니다.'})
    return {'kind':'documents','mode':'meeting_search','answerable':bool(items),'points':[],'sources':sources,
            'meetings':items,'count':len(items),'message':'선택한 회의록의 원문입니다.' if items else '현재 조회 가능한 원문이 없습니다.',
            'notice':'현재 등록된 원문 전체를 조회합니다.'}


def search(w,c,projects,question,plan,*,discussion=''):
    intent={'terms':[discussion],'oldest':False} if discussion else search_intent(question,projects)
    if not intent:return None
    if plan.get('message'):
        return {'kind':'documents','answerable':False,'points':[],'sources':[],'message':plan['message']}
    ps={p['id']:p for p in projects};matches=[];searched=0
    if discussion:
        schedule=next((re.compile(rf'(?:{pattern})(?=$|[^가-힣]|은|는|이|가|을|를|의|도|만)')
                       for pattern in _DATE_FIELDS.values() if re.fullmatch(pattern,discussion)),None)
        subject=normalized(discussion)
    for m in w.all_records(c,'meeting'):
        if m['project_id'] not in ps:continue
        doc=registered_document(m)
        if not doc or not in_scope(doc,plan) or plan.get('meeting_ids') and m['id'] not in plan['meeting_ids']:continue
        searched+=1
        scoped=plan.get('content_plans',{}).get(m['project_id'],plan)
        terms=scoped.get('search_terms')
        if terms is None:terms=intent['terms']
        lines=[l for l in document_lines(doc) if content_line(l['text'])]
        if discussion:
            hits=discussion_hits(lines,subject,schedule)
            if hits:matches.append((doc,hits))
            continue
        # All terms must occur in the registered body (or actual meeting title).
        # This is a documented keyword match, not a claim of semantic completeness.
        if coverage(doc['title']+'\n'+'\n'.join(l['text'] for l in lines),terms)<1:continue
        hits=sorted(lines,key=lambda l:coverage(l['text'],terms),reverse=True)
        hits=[l for l in hits[:2] if coverage(l['text'],terms)>0]
        matches.append((doc,hits))
    matches.sort(key=lambda x:(x[0]['title'],x[0]['meeting_id']))
    dated=[x for x in matches if x[0].get('date')];undated=[x for x in matches if not x[0].get('date')]
    dated.sort(key=lambda x:x[0]['date'],reverse=not intent['oldest'])
    sources=[];items=[]
    for doc,hits in dated+undated:
        sid='S'+str(len(sources)+1);p=ps[doc['project_id']]
        source=source_for(doc,p,sid,hits,plan.get('content_plans',{}).get(p['id'],plan))
        if discussion:source['exact_highlights']=source['line_ids']
        sources.append(source)
        items.append({'source_id':sid,'title':doc['title'],'date':doc.get('date',''),'project_name':p['name'],
                      'snippet':(hits[0].get('snippet') or hits[0]['text']) if hits else '', 'project_id':doc['project_id']})
    return {'kind':'documents','mode':'meeting_search','answerable':bool(items),'points':[],'sources':sources,'meetings':items,
            'count':len(items),'message':(f'‘{discussion}’ 관련 기록이 있는 회의록 {len(items)}건을 찾았어요.'
                if discussion else f'검색어가 일치하는 회의록 {len(items)}건입니다.') if items else (
                f"{plan['start']}에 해당 조건으로 등록된 회의록은 없습니다. 다른 회의록에 적힌 예정일과 실제 회의일은 구분해서 조회합니다."
                if plan.get('mode')=='meeting' else
                f'등록 회의록 {searched}건에서 검색 조건과 일치하는 자료를 찾지 못했어요.' if searched else
                '이 조회 범위에 확인할 수 있는 등록 회의록이 없어요.'),
            'notice':f'검색어: {" · ".join(intent["terms"])} · 조회 가능한 등록 회의록 {searched}건에서 검색했습니다. '+
                     ('회의일 오래된순입니다. ' if intent['oldest'] else '회의일 최신순입니다. ')+
                     ('회의록 본문 표현 기준입니다.' if discussion else
                      '원문에 함께 표기된 별칭은 포함하며, 연결되지 않은 다른 표현의 회의는 빠질 수 있습니다.')+
                     ((' '+plan['notice']) if plan.get('notice') else ''),
            'searched_projects':len(ps),'searched_meetings':searched}
