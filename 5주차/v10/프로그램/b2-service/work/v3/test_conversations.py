"""Conversation behavior, permissions and evidence are checked in a disposable DB."""
import pytest
from work.v3.test_connected import client, w
from work.v3.test_question_scope import speed_history, change
from work.v3.test_questions_trash import meeting
from work.v3 import conversations, question_policy
from work.v17 import questions
from work.v17.retrieval import registered_document


def test_company_project_inventory_resets_context_and_keeps_permissions(client):
    from work.v3.test_questions_trash import project

    c,_=client
    first=project(c,'해솔 컨베이어')
    second=project(c,'샛별 검사기')
    hidden=project(c,'제한 장비')
    with w.connect() as db:
        w.save(db,'project',dict(hidden,pm='team1',members=['team1']))
    c.post('/api/demo-login',json={'username':'team2'}).raise_for_status()
    previous=send(c,'해솔 프로젝트만 보여줘')
    for wording in ('우리 피엔티 프로젝트 뭐 있지?', '피엔티 프로젝트 뭐 있지?',
                    'P.N.T. 회의록 말고 프로젝트 전체 목록 보여줘',
                    '피엔티 project 뭐 있어?', 'What projects do we have at PNT?'):
        result=send(c,wording,cid=previous['id'])['messages'][-1]['result']
        assert result['mode']=='project_list'
        assert {p['id'] for p in result['projects']}=={first['id'],second['id']}
    result=send(c,'How many PNT projects are registered?')['messages'][-1]['result']
    assert result['mode']=='count' and result['count']==2


def test_company_project_inventory_does_not_remove_named_or_content_conditions():
    from work.v3.query_intent import workspace_project_query

    for wording in ('피엔티산업 프로젝트 목록', '피엔티 고객사 프로젝트 목록',
                    '피엔티 코팅 프로젝트 목록', 'PNT 프로젝트 PM 누구야?',
                    '피엔티 프로젝트 중 800 mm로 합의한 곳', 'PNT projects due tomorrow'):
        assert workspace_project_query(wording) is None


def test_unknown_customer_with_shared_equipment_asks_for_name(client):
    from work.v3.test_questions_trash import project
    c,_ = client
    press = project(c, '한빛셀 전극 롤프레스 1호기')
    query = '하람전지 롤프레스 왜 보류됐지?'
    for selected in (None, press['id']):
        result = send(c, query, p=selected)['messages'][-1]['result']
        assert result['kind'] == 'clarification' and '하람전지' in result['message']
        assert not result.get('projects') and not result['sources'] and not result['points']
    assert not question_policy.name_matches([press], query)
    for label in ('한빛셀 롤프레스', '롤프레스', '이차전지 롤프레스'):
        assert question_policy.name_matches([press], label+' 왜 보류됐지?') == [press]
    other = project(c, '하람전지 전극 롤프레스 2호기')
    assert question_policy.name_matches([press, other], query) == [other]
    assert len(question_policy.name_matches([press, other], '롤프레스 왜 보류됐지?')) == 2


@pytest.mark.parametrize('question',[
    '그럼 코팅 폭 쪽 담당이랑 기한은?', '코팅폭은 누가 언제까지 확인해?',
])
def test_attribute_topic_switch_does_not_select_equipment_project(client,question):
    from work.v3.test_questions_trash import project
    from work.v3 import chat_interpreter as language
    from work.v3.query_intent import strip_labels
    c,_=client;a=project(c,'푸른식품 코팅라인');b=project(c,'코팅 설비 제작 프로젝트')
    meeting(c,a,'코팅 폭 사양은 문지호가 2027-03-20까지 확인한다.')
    previous={'state':'done','question':'푸른식품 내열 자료 담당은?',
        'context':{'query':'내열 자료 담당은?','project_id':a['id'],'project_ids':[a['id']],'subject':'내열 자료'},
        'job':{'result':{'kind':'documents','answerable':False,'sources':[]}}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        ctx=conversations.resolve_question(w,db,actor,question,previous)
        assert ctx['project_ids']==[a['id']] and ctx['subject'].replace(' ','')=='코팅폭'
        assert '내열 자료' not in ctx['query'] and not ctx.get('clarify')
        assert not language.payload_for(w,db,actor,question,previous)['content_scope_edit']
        # Complete project names and equipment-only requests still select B.
        switched=conversations.resolve_question(w,db,actor,b['name']+' 코팅 폭은?',previous)
        assert switched['project_ids']==[b['id']]
        assert question_policy.name_matches([a,b],'코팅 프로젝트 보여줘')==[b]
        assert '코팅' in strip_labels(question,[b])


def test_equipment_count_keeps_generic_name_out_of_project_scope(client):
    from work.v3.test_questions_trash import project
    from work.v3.query_intent import relative_period, strip_labels
    c,_=client
    slitter=project(c,'새롬에너지 전극 슬리터 3호기')
    press=project(c,'한빛셀 전극 롤프레스 1호기')
    private=project(c,'권한 없는 설비',members=['team2'])
    q='작년에 고객사로 보낸 슬리터는 몇 기야?'
    previous={'state':'done','question':'한빛셀 납품일은?',
              'context':{'project_id':press['id'],'project_ids':[press['id']]}}
    with w.connect() as db:
        w.save(db,'project',dict(private,pm='team2',members=['team2']))
        actor=w.read(db,'person','team1')
        for prior in (None,previous):
            ctx=conversations.resolve_question(w,db,actor,q,prior)
            assert set(ctx['project_ids'])=={slitter['id'],press['id']}
            assert ctx['project_id'] is None and not ctx.get('clarify') and slitter['name'] not in ctx['label']
            assert ctx['time_scope']=={'mode':'period',**relative_period('작년')}
        assert question_policy.scope_projects(w,db,None,actor,q)==question_policy.scope_projects(w,db,None,actor)
        assert '슬리터' in strip_labels(q,[slitter,press])
        for explicit in (slitter['name'],slitter['id'],'새롬에너지','슬리터 3호기'):
            assert question_policy.name_matches([slitter,press],explicit+' '+q)==[slitter]
        selected=conversations.resolve_question(w,db,actor,q,project_id=slitter['id'])
        assert selected['project_ids']==[slitter['id']]


def test_unit_delivery_date_offers_candidates_and_reuses_selected_project(client,monkeypatch):
    from work.v3.test_questions_trash import project

    monkeypatch.setenv('B2_CHAT_GENERAL','1')
    c,_=client
    first=project(c,'가람 전극 롤프레스 1호기')
    second=project(c,'한울 용액 믹서 1 호기')
    single=project(c,'나래 검사기 11호기')
    private=project(c,'제한 프로젝트 1호기',members=['team1'])
    for p,day in ((first,'2026-12-18'),(second,'2027-01-16'),(single,'2027-02-20')):
        row=meeting(c,p,f'장비 납품일은 {day}로 합의했다.')
        change(row,'장비 납품일',day)
    with w.connect() as db:
        w.save(db,'project',dict(private,pm='team1',members=['team1']))
    c.post('/api/demo-login',json={'username':'team2'}).raise_for_status()

    thread=send(c,'1호기 납품일')
    original=thread['messages'][-1]
    choice=original['result']
    assert choice['kind']=='clarification'
    assert {item['id'] for item in choice['projects']}=={first['id'],second['id']}
    assert 'selection' not in original

    pick={'conversation_id':thread['id'],'choice_message_id':original['id']}
    rejected=c.post('/api/conversations/questions',json={**pick,'project_id':single['id']})
    assert rejected.status_code==422
    typed=send(c,'한울로 볼게.',cid=send(c,'1호기 납품일')['id'])['messages'][-1]
    assert typed['selection']['id']==second['id']
    assert typed['result']['values'][0]['value']=='2027-01-16'
    assert {source['project_id'] for source in typed['result']['sources']}=={second['id']}
    response=c.post('/api/conversations/questions',json={**pick,'project_id':second['id']})
    assert response.status_code==202,response.text
    chosen=response.json()['messages'][-1]
    assert chosen['selection']=={'kind':'project','id':second['id'],'label':second['name'],'message_id':original['id']}
    saved=c.get(f"/api/conversations/{thread['id']}").json()['messages']
    assert saved[0]['question']=='1호기 납품일' and 'selection' not in saved[0]
    assert saved[-1]['selection']==chosen['selection']
    result=chosen['result']
    assert result['mode']=='baseline' and result['values'][0]['value']=='2027-01-16'
    assert {s['project_id'] for s in result['sources']}=={second['id']}
    proof=c.get(f"/api/conversations/{thread['id']}/messages/{chosen['id']}/sources/{result['sources'][0]['id']}")
    assert proof.status_code==200 and proof.json()['highlight']

    continued=send(c,'그럼 1 호기 납품일은?',cid=thread['id'])['messages'][-1]['result']
    assert {s['project_id'] for s in continued['sources']}=={second['id']}
    alternate=c.post('/api/conversations/questions',json={**pick,'project_id':first['id']})
    assert alternate.status_code==202,alternate.text
    latest=alternate.json()['messages'][-1]
    assert latest['selection']['label']==first['name'] and latest['result']['values'][0]['value']=='2026-12-18'
    unique=send(c,'11호기납품일')['messages'][-1]['result']
    assert unique['values'][0]['value']=='2027-02-20'
    mismatch=send(c,'1호기 납품일',p=single['id'])['messages'][-1]['result']
    assert mismatch['kind']=='clarification' and not mismatch['answerable']
    missing=send(c,'9호기 납품일')['messages'][-1]['result']
    assert '9호기' in missing['message'] and not missing['projects']


def test_delivery_reason_uses_confirmed_change_and_respects_cutoff(client):
    from work.v3.conversation_values import delivery_answer
    from work.v3.test_questions_trash import project

    c,_=client
    p=project(c,'가람 조립 장비')
    first=meeting(c,p,'장비 납품일은 2026-12-03로 합의했다.','2026-11-02')
    change(first,'장비 납품일','2026-12-03')
    thread=send(c,'가람 장비 납품일은?')
    assert thread['messages'][-1]['result']['values'][0]['value']=='2026-12-03'
    pending=meeting(c,p,'배선 공사가 늦어 장비 납품일을 2026-12-03에서 2026-12-08로 바꿔 달라고 요청했다.','2026-11-05')
    final=meeting(c,p,'고객 공장의 전기 인입 공사가 늦어 장비 납품일을 2026-12-03에서 2026-12-10으로 변경하는 데 합의했다.','2026-11-09')
    thread=send(c,'가람 장비가 원래 언제 납품되기로 했지?')
    initial=thread['messages'][-1]['result']
    assert '2026-12-03' in initial['points'][0]['text']
    assert [source['date'] for source in initial['sources']]==[first['date']]
    latest=send(c,'일정이 왜 미뤄졌어?',cid=thread['id'])['messages'][-1]
    assert latest['result']['mode']=='recorded_schedule'
    assert '전기 인입 공사가 늦어' in latest['result']['points'][0]['text']
    cited=latest['result']['sources'][0]
    assert cited['date']=='2026-11-09'
    proof=c.get(f"/api/conversations/{thread['id']}/messages/{latest['id']}/sources/{cited['id']}")
    assert proof.status_code==200 and proof.json()['highlight']
    draft=send(c,'고객에게 보낼 문장으로 새 날짜랑 사유를 같이 적어줘.',cid=thread['id'])['messages'][-1]['result']
    assert draft['mode']=='record_value_presentation'
    assert '2026-12-10' in draft['points'][0]['text'] and '전기 인입' in draft['points'][0]['text']
    assert [source['date'] for source in draft['sources']]==['2026-11-09']
    actual='그럼 장비가 이미 납품됐다는 뜻이야?'
    unknown=send(c,actual,cid=thread['id'])['messages'][-1]['result']
    assert '실제 납품 여부는 확인하지 못했' in unknown['message']
    assert '2026-12-10' in unknown['points'][0]['text']
    complete=meeting(c,p,'장비는 2026-12-10에 납품을 완료했다.','2026-12-11')
    confirmed=send(c,actual,cid=thread['id'])['messages'][-1]['result']
    assert confirmed['mode']=='recorded_status' and '납품을 완료했다' in confirmed['points'][0]['text']
    assert [source['date'] for source in confirmed['sources']]==[complete['date']]
    doc=registered_document(first)
    original='가람 장비가 원래 언제 납품되기로 했지?'
    earlier={'state':'done','question':original,
             'context':{'query':original,'project_ids':[p['id']]},
             'job':{'result':{'answerable':True,'sources':[{
                 'project_id':p['id'],'meeting_id':doc['meeting_id'],'fingerprint':doc['fingerprint'],
                 'line_ids':[first['lines'][-1]['id']],
             }]}}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        context,result=delivery_answer(w,db,actor,'일정이 왜 미뤄졌어?',earlier)
        assert result['answerable'] and '전기 인입 공사가 늦어' in result['points'][0]['text']
        assert [source['meeting_id'] for source in result['sources']]==[final['id']]
        assert result['sources'][0]['line_ids']==[final['lines'][-1]['id']]
        earlier['context']['time_scope']={'mode':'as_of','end':pending['date']}
        context,result=delivery_answer(w,db,actor,'일정이 왜 미뤄졌어?',earlier)
        assert context['time_scope']['end']==pending['date']
        assert not result['answerable'] and not result['sources']


def test_verified_value_restatement_keeps_project_and_as_of_date(client, monkeypatch):
    from work.v3.test_questions_trash import project

    c,_=client
    monkeypatch.setenv('B2_CHAT_GENERAL','1')
    p=project(c,'나래 배합 설비')
    project(c,'가람 조립 설비')
    old=meeting(c,p,'장비 납품일은 2026-12-03로 합의했다.','2026-11-02')
    new=meeting(c,p,'장비 납품일은 2026-12-10로 합의했다.','2026-11-09')
    change(old,'장비 납품일','2026-12-03')
    change(new,'장비 납품일','2026-12-10')
    thread=send(c,'나래 장비 납품일은 2026-11-05 기준 언제야?')
    assert thread['messages'][-1]['result']['values'][0]['value']=='2026-12-03'
    for query, expected in (
        ('그 날짜를 영어로 한 줄만 적어줘.', 'The agreed date is 2026-12-03.'),
        ('그 값만 적어줘.', '2026-12-03'),
    ):
        answer=send(c,query,cid=thread['id'])['messages'][-1]['result']
        assert answer['mode']=='record_value_presentation'
        assert answer['message']==expected and not answer['sources']
    for query in ('영어로', '영어로 말해줘', 'In English, please!'):
        message = send(c,query,cid=thread['id'])['messages'][-1]
        answer = message['result']
        assert answer['mode']=='record_value_presentation' and answer['message']=='The agreed date is 2026-12-03.'
        sid = answer['sources'][0]['id']
        proof = c.get(f"/api/conversations/{thread['id']}/messages/{message['id']}/sources/{sid}")
        assert proof.status_code==200 and proof.json()['meeting_id']==old['id'] and proof.json()['highlight']
    answer=send(c,'그럼 납품일은?',cid=thread['id'])['messages'][-1]['result']
    assert answer['values'][0]['value']=='2026-12-03'
    assert [source['date'] for source in answer['sources']]==['2026-11-02']


def test_bare_number_followup_uses_one_verified_value_and_opens_original(client):
    from work.v3.test_questions_trash import project

    c, _ = client
    p = project(c, '나래 압연 설비')
    other = project(c, '마루 압연 설비')
    original = '압연 속도는 135.0 m / min으로 합의했다.'
    record = meeting(c, p, original, '2026-11-10')
    change(record, '압연 속도', '135 m/min')

    for query in ('135', '5'):
        standalone = send(c, query)['messages'][-1]['result']
        assert standalone['kind'] == 'clarification' and not standalone['sources']
    assert c.post('/api/conversations/questions',json={'question':'가'}).status_code == 422
    thread = send(c, '나래 압연 속도 얼마야?')
    assert thread['messages'][-1]['result']['values'][0]['value'] == '135 m/min'
    for query in ('135', '135m/min?', '135.0 M / MIN 맞아?', '135 m·min⁻¹', '그럼 135?'):
        message = send(c, query, cid=thread['id'])['messages'][-1]
        result = message['result']
        assert result['message'].startswith('네.') and '135 m/min' in result['message']
        sid = result['sources'][0]['id']
        proof = c.get(f"/api/conversations/{thread['id']}/messages/{message['id']}/sources/{sid}")
        assert proof.status_code == 200
        data = proof.json()
        assert [line['text'] for line in data['lines'] if line['id'] in data['highlight']] == [original]
    different = send(c, '135 rpm', cid=thread['id'])['messages'][-1]['result']
    assert '단위는 원문과 달라요' in different['message']
    for query in ('1135', '5'):
        different = send(c, query, cid=thread['id'])['messages'][-1]['result']
        assert not different['message'].startswith('네.') and '135 m/min' in different['message']
    switched = send(c, '135', cid=thread['id'], p=other['id'])['messages'][-1]['result']
    assert switched['kind'] == 'clarification' and not switched['sources']


def test_agreed_measurement_without_change_event_supports_bare_value_followup(client,monkeypatch):
    from work.v3.test_questions_trash import project

    c,_=client
    p=project(c,'솔담 계측 설비')
    original='검사 조도는 430 lx로 합의했다.'
    old=meeting(c,p,'검사 조도는 400 lx로 합의했다.','2026-11-09')
    latest=meeting(c,p,original,'2026-11-13')
    monkeypatch.setattr(questions,'answer_job',lambda *a,**kw:pytest.fail('A direct registered agreement needs no model'))
    history=send(c,'2026-11-10 기준 검사 조도는 얼마야?',p=p['id'])
    historical=history['messages'][-1]['result']
    assert historical['values'][0]['value']=='400 lx'
    assert historical['sources'][0]['date']==old['date']
    same_scope=send(c,'그럼 검사 조도는?',cid=history['id'])['messages'][-1]['result']
    assert same_scope['values'][0]['value']=='400 lx'

    thread=send(c,'솔담 계측 설비 검사 조도는 얼마야?')
    result=thread['messages'][-1]['result']
    assert result['mode']=='recorded_measurement'
    assert result['values'][0]['value']=='430 lx'
    msg=send(c,'430',cid=thread['id'])['messages'][-1]
    assert msg['result']['message'].startswith('네.') and '합의값' in msg['result']['message']
    sid=msg['result']['sources'][0]['id']
    proof=c.get(f"/api/conversations/{thread['id']}/messages/{msg['id']}/sources/{sid}").json()
    assert proof['meeting_id']==latest['id']
    assert [line['text'] for line in proof['lines'] if line['id'] in proof['highlight']]==[original]


@pytest.mark.parametrize('date,line',[
    ('2026-11-14','검사 조도는 470 lx로 올려 달라고 요청했다.'),
    ('2026-11-14','검사 조도 430 lx 합의는 취소했다.'),
    ('2026-11-13','검사 조도는 470 lx로 합의했다.'),
])
def test_document_measurement_defers_when_a_newer_or_same_day_record_needs_interpretation(client,date,line):
    from work.v3.test_questions_trash import project
    from work.v3.question_scope import plan_question

    c,_=client
    p=project(c,'솔담 계측 설비')
    meeting(c,p,'검사 조도는 430 lx로 합의했다.','2026-11-13')
    meeting(c,p,line,date)
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        q='검사 조도는 얼마야?'
        assert question_policy.quick_answer(w,db,[p],actor,q,p['id'],
            plan_question(q,questions.corpus(w,db,[p['id']]))) is None


@pytest.mark.parametrize('day,original,value,note',[
    ('2026-11-14','검사 조도는 470 lx로 합의했다.','470 lx',''),
    ('2026-11-14','검사 조도는 470 lx로 올려 달라고 요청했다.',None,'새 값의 요청'),
    ('2026-11-14','검사 조도 430 lx 합의는 취소했다.',None,'이전 합의를 취소'),
    ('2026-11-13','검사 조도는 470 lx로 합의했다.',None,'서로 다른 합의값'),
    ('2026-11-13','검사 조도는 430.0 LX로 합의했다.','430 lx',''),
])
def test_ledger_value_checks_same_day_and_newer_registered_originals(client,monkeypatch,day,original,value,note):
    from work.v3.test_questions_trash import project

    c,_=client
    p=project(c,'솔담 계측 설비')
    old=meeting(c,p,'검사 조도는 430 lx로 합의했다.','2026-11-13')
    change(old,'검사 조도','430 lx')
    fresh=meeting(c,p,original,day)
    monkeypatch.setattr(questions,'answer_job',lambda *a,**kw:pytest.fail('Read both registered originals before replying'))
    thread=send(c,'솔담 검사 조도는 얼마야?',p=p['id'])
    msg=thread['messages'][-1]
    result=msg['result']
    proofs=[c.get(f"/api/conversations/{thread['id']}/messages/{msg['id']}/sources/{src['id']}")
            for src in result['sources']]
    assert all(proof.status_code==200 and proof.json()['highlight'] for proof in proofs)
    if value is not None:
        assert len(result['values'])==1
        assert float(result['values'][0]['value'].split()[0])==float(value.split()[0])
        if day!=old['date']:
            assert {proof.json()['meeting_id'] for proof in proofs}=={fresh['id']}
    else:
        assert note in result['message']
        assert [item['value'] for item in result['values']]==(['430 lx'] if note=='새 값의 요청' else [])
        assert {proof.json()['meeting_id'] for proof in proofs}=={old['id'],fresh['id']}
        assert send(c,'470',cid=thread['id'])['messages'][-1]['result']['kind']=='clarification'
    if day>old['date']:
        past=send(c,'2026-11-13 기준 검사 조도는 얼마야?',p=p['id'])['messages'][-1]['result']
        assert past['values'][0]['value']=='430 lx'
        assert {src['date'] for src in past['sources']}=={old['date']}


def test_request_after_unlisted_revocation_does_not_reinstate_old_agreement(client):
    from work.v3.test_questions_trash import project

    c,_=client
    p=project(c,'봄결 조립 설비')
    old=meeting(c,p,'가이드 간극은 0.8 mm로 합의했다.','2026-11-13')
    change(old,'가이드 간극','0.8 mm')
    meeting(c,p,'기존 가이드 간극 0.8 mm 합의를 철회했다.','2026-11-14')
    meeting(c,p,'고객은 가이드 간극을 1 mm로 조정해 달라고 요청했다.','2026-11-15')
    reply=send(c,'가이드 간극은 얼마야?',p=p['id'])['messages'][-1]['result']
    assert not reply['values'] and '새 값의 요청' in reply['message']
    assert any('철회했다' in point['text'] for point in reply['points'])


@pytest.mark.parametrize('question', ['그거 왜 보류됐어?', '그 변경안은 왜 보류된 거야?', '해당 안건이 보류된 사유는?'])
def test_hold_reason_asks_for_topic_when_one_summary_group_has_multiple_items(client,question):
    from work.v3.test_questions_trash import project

    c,_=client
    selected=project(c,'늘편 조립 설비')
    meeting(c,selected,'내압 검사 압력은 성적서가 누락되어 변경안을 보류했다.\n'
                       '이송 속도는 롤 표면 편차가 발생해 변경안을 보류했다.')
    thread=send(c,'늘편 프로젝트 요약해줘')
    summary=thread['messages'][-1]['result']
    assert len(summary['points'])==1
    result=send(c,question,cid=thread['id'])['messages'][-1]['result']
    assert result['kind']=='clarification'
    assert '항목명' in result['message'] and not result['sources']


def test_english_status_keeps_selected_project_and_new_evidence(client):
    from work.v3.test_questions_trash import project

    c,_=client
    selected=project(c,'늘편 조립 설비')
    other=project(c,'한결 조립 설비')
    shipment=meeting(c,selected,'장비 출하 완료는 확인되지 않았다.','2026-11-18')
    inspection=meeting(c,selected,'장비 검수는 아직 실시하지 않았다.','2026-11-22')
    meeting(c,other,'장비 검수는 완료했다.','2026-11-24')
    thread=send(c,'장비 출하는 실제로 했어?',p=selected['id'])

    def confirm(question, expected, proof):
        message=send(c,question,p=selected['id'],cid=thread['id'])['messages'][-1]
        result=message['result']
        text=' '.join([result.get('message',''),*(point['text'] for point in result['points'])])
        assert expected in text
        assert len(result['sources'])==1
        source=result['sources'][0]
        original=c.get(f"/api/conversations/{thread['id']}/messages/{message['id']}/sources/{source['id']}")
        assert original.status_code==200
        assert original.json()['meeting_id']==proof['id']
        assert original.json()['highlight']

    confirm('In English, please.','was not confirmed',shipment)
    confirm('영어로 답하되 장비 검수가 실제로 끝났는지 확인해줘.','inspection was not carried out',inspection)


@pytest.mark.parametrize('respond',[True,False])
def test_english_term_after_project_lookup_sends_only_the_public_term(client,monkeypatch,respond):
    from work.v3 import term_definition
    from work.v3.chat_model import IncompleteGenerationError
    from work.v3.test_questions_trash import project

    c,_=client
    selected=project(c,'늘편 조립 설비')
    meeting(c,selected,'장비 설치는 완료했다.')
    prior=send(c,'장비 설치는 실제로 했어?',p=selected['id'])

    def define(model,request):
        assert request.payload['term']=='FAT'
        assert set(request.payload)=={'term','domain'}
        assert 'plain English' in request.system
        assert request.schema is None
        if not respond:
            raise IncompleteGenerationError()
        return 'FAT stands for Factory Acceptance Test.'

    monkeypatch.setattr(term_definition.LocalModel,'generate_text',define)
    result=send(c,'그럼 FAT가 뭔지 영어로 간단히 설명해줘.',cid=prior['id'])['messages'][-1]['result']
    assert result['mode']=='term_definition'
    assert result['answerable']==respond and not result['sources']
    assert ('Factory Acceptance Test' if respond else 'try again') in result['message']


def test_previous_answer_summary_preserves_cited_agreement_and_request(client,monkeypatch):
    from work.v3.test_questions_trash import project

    c,_=client
    monkeypatch.setenv('B2_CHAT_GENERAL','1')
    p,agreed,requested,newer=speed_history(c)
    project(c,'다른 검사 설비')
    thread=send(c,f"{p['name']} 압연 속도는 2026-11-12 기준 얼마야?")
    first=thread['messages'][-1]['result']
    assert first['mode']=='baseline'
    assert {source['date'] for source in first['sources']}=={agreed['date'],requested['date']}

    message=send(c,'방금 답변을 요약해줘.',cid=thread['id'])['messages'][-1]
    summary=message['result']
    assert summary['mode']=='record_value_presentation' and summary['answerable']
    dates={source['id']:source['date'] for source in summary['sources']}
    assert set(dates.values())=={agreed['date'],requested['date']}
    assert newer['date'] not in dates.values()
    for value,day,words in (
        ('120 m/min',agreed['date'],'합의'),
        ('135 m/min',requested['date'],'요청'),
    ):
        point=next(point for point in summary['points'] if value in point['text'] and words in point['text'])
        citation=next(sid for sid in point['sources'] if dates[sid]==day)
        original=c.get(f"/api/conversations/{thread['id']}/messages/{message['id']}/sources/{citation}")
        assert original.status_code==200 and original.json()['highlight']

    followup=send(c,'그럼 압연 속도는?',cid=thread['id'])['messages'][-1]['result']
    assert followup['values'][0]['value']=='120 m/min'
    assert {source['date'] for source in followup['sources']}=={agreed['date'],requested['date']}
    assert all(source['project_id']==p['id'] for source in followup['sources'])

    with w.connect() as db:
        record=w.read(db,'meeting',requested['id'])
        w.save(db,'meeting',{**record,'deleted_at':w.now()})
    result=send(c,'앞 답변 정리해줘.',cid=thread['id'])['messages'][-1]['result']
    assert not result['answerable'] and not result['sources'] and not result['points']


def test_requested_value_and_reason_respect_cutoff_until_asked_for_current(client):
    from work.v3.test_questions_trash import project

    c,_=client
    p=project(c,'나루 전극 건조기')
    for day,value,state,body in (
        ('2026-10-03','115 ℃','확정','건조 온도 상한을 115 ℃로 합의했다.'),
        ('2026-10-13','130 ℃','요청','처리량을 높이고자 건조 온도 상한 130 ℃를 제안했다. 시험 전까지 승인을 보류했다.'),
        ('2026-10-21','122 ℃','확정','건조 온도 상한을 122 ℃로 합의했다.'),
        ('2026-10-22','130 ℃','요청','다른 소재를 시험하고자 건조 온도 상한 130 ℃를 요청했다. 승인을 보류했다.'),
    ):
        change(meeting(c,p,body,day),'건조 온도 상한',value,state)
    thread=send(c,'나루 건조 온도 상한을 2026-10-15 기준으로 보면 몇 도야?')
    initial=thread['messages'][-1]['result']
    assert initial['values'][0]['value']=='115 ℃'
    assert '130 ℃ 요청의 승인이 보류' in initial['points'][0]['text']
    for question in ('130도까지 올려달라고 한 이유가 뭐였어?','고객이 요청한 온도는 몇 도였어?'):
        requested=send(c,question,cid=thread['id'])['messages'][-1]['result']
        assert requested['mode']=='requested_value'
        assert '처리량을 높이고자' in requested['points'][0]['text']
        assert [source['date'] for source in requested['sources']]==['2026-10-13']
    current=send(c,'지금은 결국 얼마로 정했어?',cid=thread['id'])['messages'][-1]['result']
    assert current['values'][0]['value']=='122 ℃'
    assert {source['date'] for source in current['sources']}=={'2026-10-21','2026-10-22'}
    translated=send(c,'방금 확정된 값만 영어로 한 문장으로 전달해줘.',cid=thread['id'])['messages'][-1]['result']
    assert translated['message']=='The agreed value is 122 °C.'


def test_temperature_comparison_uses_the_previous_two_verified_projects(client,monkeypatch):
    from work.v3.test_questions_trash import project

    c,_=client
    monkeypatch.setenv('B2_CHAT_GENERAL','1')
    a=project(c,'푸른소재 건조 설비')
    b=project(c,'연수전지 건조 설비')
    for p,value,cause in ((a,'122.5 ℃','처리량을 높이고자'),(b,'108.2 ℃','변색을 방지하기 위해')):
        row=meeting(c,p,f'{cause} 건조 온도 상한은 {value}로 합의했다.')
        change(row,'건조 온도 상한',value)
    thread=send(c,'푸른소재 건조 온도 상한은 얼마야?')
    send(c,'연수전지 건조 온도 상한은 얼마야?',cid=thread['id'])
    result=send(c,'두 프로젝트 중 어느 쪽이 몇 도 높아?',cid=thread['id'])['messages'][-1]['result']
    assert '푸른소재' in result['message'] and '14.3 ℃ 높아요' in result['message']
    assert {source['project_id'] for source in result['sources']}=={a['id'],b['id']}
    incomparable=send(c,'두 프로젝트 중 어느 쪽이 몇 mm 높아?',cid=thread['id'])['messages'][-1]['result']
    assert not incomparable['answerable'] and not incomparable['sources']
    general=send(c,'잠깐 다른 얘기. 14 곱하기 11은? 숫자만.',cid=thread['id'])['messages'][-1]['result']
    assert general['message']=='154' and not general['sources']
    reason=send(c,'아까 연수전지에서 왜 그렇게 정했다고 했어?',cid=thread['id'])['messages'][-1]['result']
    assert reason['mode']=='agreement_reason' and '변색을 방지하기 위해' in reason['points'][0]['text']
    assert {source['project_id'] for source in reason['sources']}=={b['id']}


def test_project_mention_can_be_followed_by_a_cited_test_agreement(client):
    from work.v3.test_questions_trash import project

    c,_=client
    p=project(c,'새봄 전극 건조기')
    other=project(c,'다래 전극 건조기')
    row=meeting(c,p,'샘플 시험에서 주름이 생겨 건조 온도 상한을 122 ℃로 합의했다.','2026-10-21')
    latest=meeting(c,p,'건조 온도 상한을 다음 납품 물량부터 125 ℃로 합의했다.','2026-10-30')
    irrelevant=meeting(c,other,'샘플 검사에서 접착력을 시험했다.','2026-10-21')
    change(row,'건조 온도 상한','122 ℃')
    change(latest,'건조 온도 상한','125 ℃')
    change(irrelevant,'시험 온도 상한','128 ℃')
    thread=send(c,'등록된 회의록 중 샘플 주름을 언급한 프로젝트도 있어?')
    match=thread['messages'][-1]['result']
    assert match['mode']=='project_mention'
    assert {source['project_id'] for source in match['sources']}=={p['id']}
    followup=send(c,'그 시험 뒤에 정한 상한은 얼마였어?',cid=thread['id'])['messages'][-1]['result']
    assert followup['values'][0]['value']=='122 ℃'
    assert {source['date'] for source in followup['sources']}=={row['date']}


def test_project_method_search_distinguishes_agreement_and_trial(client):
    from work.v3.test_questions_trash import project

    c,_=client
    a=project(c,'솔내 검사기')
    b=project(c,'들샘 검사기')
    decision=meeting(c,a,'고객과 합의: 간섭 검사는 동축 조명 방식을 적용한다. 오검출을 줄이기 위해 차광 패널을 추가한다.','2026-09-08')
    meeting(c,b,'동축 조명 방식은 검토만 했다. 측면 조명 방식 적용에 합의했다.','2026-09-15')
    replacement=meeting(c,b,'동축 조명 방식 대신 정면 조명 방식을 적용하기로 합의했다.','2026-09-19')
    thread=send(c,'동축 조명 방식을 적용하기로 확정한 프로젝트만 보여줘.')
    result=thread['messages'][-1]['result']
    assert [s['date'] for s in result['sources']]==[decision['date']]
    followup=send(c,'들샘은 어떤 방식을 적용하기로 했어?',cid=thread['id'])['messages'][-1]['result']
    assert '정면 조명' in followup['points'][0]['text']
    assert [s['date'] for s in followup['sources']]==[replacement['date']]

    thread=send(c,'회의록에서 차광 패널 얘기 나온 프로젝트 있어?')
    followup=send(c,'그거 왜 설치하기로 했는데?',cid=thread['id'])['messages'][-1]['result']
    assert '오검출을 줄이기 위해' in followup['points'][0]['text']
    assert [s['date'] for s in followup['sources']]==[decision['date']]


def test_explicit_project_dispatch_requires_completed_dispatch_on_the_stated_date(client):
    from work.v3.test_questions_trash import project

    c,_=client
    a=project(c,'솔내 검사기')
    b=project(c,'들샘 검사기')
    shipped=meeting(c,a,'검사기 1대가 2025-09-21에 고객사로 출하 완료됐다.','2025-09-24')
    meeting(c,a,'검사기는 2025-09-26에 현장 설치 완료했다.','2025-09-27')
    meeting(c,b,'검사기는 2025-10-04에 출하 예정이다.','2025-09-26')
    thread=send(c,'솔내 검사기는 실제로 고객사에 언제 보냈어?')
    result=thread['messages'][-1]['result']
    assert [s['date'] for s in result['sources']]==[shipped['date']]
    assert '2025-09-21' in result['points'][0]['text']
    missing=send(c,'들샘 것도 실제로 출하된 날짜가 있어?',cid=thread['id'])['messages'][-1]['result']
    assert missing['mode']=='recorded_shipment_date' and not missing['answerable'] and not missing['sources']


def test_portfolio_dispatch_distinguishes_project_schedule_and_actual_shipment(client, monkeypatch):
    from work.v3.test_questions_trash import project

    c,_=client
    monkeypatch.setenv('B2_CHAT_SHIPMENT_INTENT','1')
    a=project(c,'해담 전극 슬리터 1호기')
    b=project(c,'늘빛 전극 슬리터 2호기')
    hidden=project(c,'비공개 전극 슬리터',members=['team1'])
    planned=meeting(c,a,'장비 납품일은 2026-11-24로 합의했다.','2026-11-10')
    change(planned,'장비 납품일','2026-11-24')
    completed='2025-10-25에 슬리터 2대를 고객사로 출하했다.'
    meeting(c,b,completed,'2026-11-11')
    meeting(c,b,completed,'2026-11-12')
    meeting(c,b,'슬리터 2호기는 2026-12-04에 출고할 예정이다.','2026-11-14')
    meeting(c,a,'2026-11-01에 슬리터 5대를 출고할 예정이다.','2026-11-13')
    meeting(c,hidden,'2025-11-01에 슬리터 99대를 출하했다.','2026-11-14')
    c.post('/api/demo-login',json={'username':'team2'}).raise_for_status()
    for question in ('배터리 슬리터 설비 몇 대 나갔어?', '작년에 고객사로 보낸 슬리터는 몇 기야?',
                     '2025년부터 2025년까지 슬리터 몇 기 출고했어?'):
        msg=send(c,question,p=a['id'])['messages'][-1]
        result=msg['result']
        assert '전체 프로젝트' in msg['context_label']
        assert result['mode']=='shipment_total_unavailable' and 'count' not in result
        assert [point['text'] for point in result['points']]==[completed]
        assert [source['project_id'] for source in result['sources']]==[b['id']]
    thread=send(c,'이 설비 출고 일정은 언제야?')
    choice=thread['messages'][-1]['result']
    assert {p['id'] for p in choice['projects']}=={a['id'],b['id']}
    shipment=send(c,b['name'],cid=thread['id'])['messages'][-1]['result']
    assert shipment['mode']=='recorded_schedule' and '예정' in shipment['message']
    assert [point['text'] for point in shipment['points']]==['슬리터 2호기는 2026-12-04에 출고할 예정이다.']
    assert {source['project_id'] for source in shipment['sources']}=={b['id']}
    meeting(c,b,'슬리터 2호기 출고 일정은 보류했다.','2026-11-15')
    held=send(c,'이 설비 출고 일정은 언제야?',p=b['id'])['messages'][-1]['result']
    assert not held['answerable'] and not held['points']
    result=send(c,'이 설비 납품일 언제야?',p=a['id'])['messages'][-1]['result']
    assert '2026-11-24' in result['points'][0]['text']
    assert {source['project_id'] for source in result['sources']}=={a['id']}
    unknown=send(c,'셀히터 설비 몇 년도에 몇 대 나갔어?')['messages'][-1]['result']
    assert not unknown['answerable'] and '실제 출하 근거를 확인하지 못했어요' in unknown['message']
    assert not unknown['sources']


def test_missing_project_field_keeps_scope_and_reports_record_count(client, monkeypatch):
    from work.v3.test_questions_trash import project

    c,_ = client
    selected = project(c,'온길 전극 설비')
    other = project(c,'해솔 시험 설비')
    empty = project(c,'가람 신규 설비')
    meeting(c,selected,'건조 온도가 안정적으로 유지됐다. 날인 상태를 점검했다.','2026-10-06')
    meeting(c,other,'챔버 압력 0.4 MPa로 합의했다. 합의일: 2026-10-08.','2026-10-09')
    monkeypatch.setattr(questions,'generate',lambda *a,**kw:pytest.fail('Absent field must not generate a value'))
    for wording,field in (('챔버 압력은 얼마야?','챔버 압력'),('운전 속도는 얼마야?','운전 속도'),
                          ('합의 날짜는 언제야?','합의 날짜')):
        outcome=send(c,wording,p=selected['id'])['messages'][-1]['result']
        assert not outcome['answerable'] and not outcome['sources'] and not outcome['points']
        assert selected['name'] in outcome['message'] and field in outcome['message'] and '1건' in outcome['message']
        assert other['name'] not in outcome['message'] and '2026-10-06' not in outcome['message']
    none=send(c,'압력은 얼마야?',p=empty['id'])['messages'][-1]['result']
    assert '등록 회의록이 없어요' in none['message'] and none['searched_meetings']==0


def test_similar_case_rechecks_access_and_agreement(client, monkeypatch):
    from work.v3 import chat_model, similar_cases
    from work.v3.test_questions_trash import project

    class Inline:
        def submit(self, fn, *args):
            fn(*args)

    c,_ = client
    monkeypatch.setenv('B2_CHAT_SIMILAR_CASES','1')
    monkeypatch.setattr(questions,'POOL',Inline())
    monkeypatch.setattr(similar_cases,'_rank',lambda w,docs,q,trace:{mid:1 for mid in docs})
    def no_generation(*args):
        pytest.fail('A single verified case must not wait for prose generation')
    monkeypatch.setattr(chat_model.LocalModel,'generate_text',no_generation)
    current = project(c,'새빛 전극 설비')
    reference = project(c,'해봄 전극 설비')
    hidden = project(c,'비공개 전극 설비',members=['team1'])
    for p,speed in ((current,95),(reference,105),(hidden,999)):
        doc = meeting(c,p,f'압연 속도 상향 시험 중 온도 편차가 발생했다.\n'
                        f'냉각을 보완해 재시험했다.\n압연 속도는 {speed} m/min으로 합의했다.','2025-09-12')
        item = change(doc,'압연 속도',f'{speed} m/min',review_state='확인됨',
                      evidence=[doc['lines'][-1]['id']])
        if p==reference:
            confirmed = item
    c.post('/api/demo-login',json={'username':'team2'}).raise_for_status()
    opening = send(c,'새빛에서 압연 속도를 올린 뒤 온도 편차가 생겼어. 비슷한 사례 있어?',p=current['id'])
    message = opening['messages'][-1]
    result = message['result']
    assert message['progress']=={'mode':'similar_cases','stage':'complete','searched_meetings':2,
                                 'matched_cases':1,'verified_locations':3}
    assert [case['project_id'] for case in result['cases']]==[reference['id']]
    assert all(source['project_id']==reference['id'] for source in result['sources'])
    assert result['points'][0]['text']=='냉각을 보완해 재시험했다.'
    assert '999' not in result['message']
    vague = send(c,'현재 프로젝트에 어려움이 있는데 어떻게 해결하는 게 좋을까?',p=current['id'])
    clarification = vague['messages'][-1]['result']
    assert clarification['mode']=='similar_case_details' and '증상' in clarification['message']
    resumed=send(c,'압연 속도를 올렸더니 온도 편차가 생겼어.',cid=vague['id'])
    result=resumed['messages'][-1]['result']
    assert [case['project_id'] for case in result['cases']]==[reference['id']]
    assert '냉각' in result['message'] and '비교' in result['message']
    with w.connect() as db:
        w.save(db,'change_event',{**confirmed,'review_state':'제외'})
    followup = send(c,'그때 최종 합의된 속도는 얼마였어?',cid=opening['id'])['messages'][-1]['result']
    assert followup['mode']=='similar_case_outcome' and not followup['answerable'] and not followup['sources']


def test_incident_recommendation_uses_same_project_original_and_remembers_general_followup(client, monkeypatch):
    from types import SimpleNamespace
    from work.v3 import chat_model
    from work.v3.test_questions_trash import project

    c, _ = client
    monkeypatch.setenv('B2_CHAT_SIMILAR_CASES', '1')
    monkeypatch.setenv('B2_CHAT_GENERAL', '1')
    monkeypatch.setattr(questions,'POOL',SimpleNamespace(submit=lambda fn,*args:fn(*args)))
    current = project(c, '하람전지 전극 롤프레스 1호기')
    unrelated = project(c, '다른 포장 설비')
    hidden = project(c, '열람 불가 시험 설비', members=['team1'])
    prior = '압연 속도 135 m/min 변경을 보류하고 기존 120 m/min을 유지한다.'
    original = meeting(c, current, prior, '2026-07-16')
    meeting(c, current, '냉각 보완 후 135 m/min 연속 운전 시험에서 롤 온도 기준을 충족했다.', '2026-11-24')
    meeting(c, unrelated, '포장 두께 편차가 발견되어 완충재 변경을 보류했다.', '2026-11-25')
    meeting(c, hidden, '압연 속도 시험에서 퓨즈 소손이 발생해 보류했다.', '2026-11-26')
    c.post('/api/demo-login', json={'username':'team2'}).raise_for_status()
    monkeypatch.setattr(chat_model.LocalModel, 'generate_text', lambda *a, **kw: pytest.fail('Electrical guidance should use bounded checks'))

    issue = ('FAT 진행 중 압연속도를 키우면서 퓨즈가 탔어. 재설계할 수 없는데 이전에는 어떻게 했었어?')
    for ask in (issue, issue + ' 일반적인 답변으로 해줘'):
        thread = send(c, '하람전지 전극 롤프레스 1호기에서 ' + ask)
        message = thread['messages'][-1]
        result = message['result']
        assert result['mode'] == 'similar_cases' and not result['cases']
        assert {record['project_id'] for record in result['related_records']} == {current['id']}
        assert all(record['current_project'] for record in result['related_records'])
        assert '전기·안전 담당자' in ' '.join(result['general_checks'])
        cited = next(record for record in result['related_records'] if record['meeting_id']==original['id'])
        proof = c.get(f"/api/conversations/{thread['id']}/messages/{message['id']}/sources/{cited['source_id']}")
        assert proof.status_code == 200
        assert [line['text'] for line in proof.json()['lines'] if line['id'] in proof.json()['highlight']] == [prior]
    for query in ('일반적인 답변으로 해줘', '일반적인 답변으로 다시 알려줘'):
        followup = send(c, query, cid=thread['id'])['messages'][-1]['result']
        assert followup['mode'] == 'similar_cases'
        assert not followup['sources'] and '전기·안전 담당자' in ' '.join(followup['general_checks'])


def test_incident_recommendation_finds_prior_project_and_adds_general_checks(client, monkeypatch):
    from types import SimpleNamespace
    from work.v3 import chat_model, similar_cases
    from work.v3.test_questions_trash import project

    c, _ = client
    monkeypatch.setenv('B2_CHAT_SIMILAR_CASES', '1')
    monkeypatch.setenv('B2_CHAT_GENERAL', '1')
    monkeypatch.setattr(questions,'POOL',SimpleNamespace(submit=lambda fn,*args:fn(*args)))
    monkeypatch.setattr(similar_cases, '_rank', lambda w, docs, q, trace:{mid:1 for mid in docs})
    p = project(c, '서로 권취 설비')
    body = ('권취 장력 변경 후 권취 불량이 발생했다.\n'
            '장력 조건을 조정해 재시험했다.\n권취 장력은 12 kg으로 변경 합의했다.')
    recorded = meeting(c, p, body, '2026-09-12')
    change(recorded,'권취 장력','12 kg',review_state='확인됨',evidence=[recorded['lines'][-1]['id']])
    checks = ['불량이 발생한 권취 조건과 정상 제품의 검사 기록을 비교해 보세요.']

    def suggest(model, request):
        assert request.payload['past_actions'] == ['장력 조건을 조정해 재시험했다.']
        return checks[0]

    monkeypatch.setattr(chat_model.LocalModel,'generate_text',suggest)
    result = send(c,'FAT 중 권취 장력을 변경한 뒤 권취 불량이 발생했어. 이전 프로젝트에서도 유사한 문제가 있었어?')['messages'][-1]['result']
    assert result['mode']=='similar_cases' and result['general_checks']==checks
    assert [case['project_id'] for case in result['cases']]==[p['id']]
    assert result['sources']


def test_pending_requests_excludes_resolved_and_inaccessible_topics(client):
    from work.v3.test_questions_trash import project
    c,_=client
    current=project(c,'가상 검증 라인')
    private=project(c,'개별 검증 라인',members=['team1'])
    pending=meeting(c,current,'온도 상한 변경은 보류했다.','2026-10-01')
    request=meeting(c,current,'고객은 냉각 방식 변경을 요청했다.','2026-10-02')
    resolved=meeting(c,current,'고객과 냉각 방식 변경에 합의했다.','2026-10-03')
    other=meeting(c,private,'고객은 조명 조도 변경을 요청했다.','2026-10-04')
    for m,title,state in ((pending,'온도 상한','보류'),(request,'냉각 방식','요청'),
                          (resolved,'냉각 방식','확정'),(other,'조명 조도','요청')):
        change(m,title,'',state,review_state='확인됨',evidence=[m['lines'][-1]['id']])
    c.post('/api/demo-login',json={'username':'team2'}).raise_for_status()
    result=send(c,'아직 결론이 안 난 요청만 보여줘')['messages'][-1]['result']
    assert result['mode']=='pending_change_requests'
    assert [point['text'] for point in result['points']]==['온도 상한 변경은 보류했다.']
    assert len(result['sources'])==1 and result['sources'][0]['date']==pending['date']


def test_requested_change_followup_uses_the_same_agenda(client, monkeypatch):
    from work.v3.test_questions_trash import project
    c,_=client
    p=project(c,'가상소재 배기 장치')
    record=meeting(c,p,'1. 배기 변경\n변경안을 보류했다.\n사유는 시험 설비를 사용할 수 없었기 때문이다.\n'
                     '고객은 배기 풍량을 800 m3/h로 올려 달라고 요청했다.\n'
                     '2. 다른 변경\n변경안을 보류했다. 사유는 도면이 늦게 왔기 때문이다.','2026-10-01')
    monkeypatch.setattr(questions,'generate',lambda *args,**kwargs:pytest.fail('The cited agenda answers directly'))
    first=send(c,'가상소재 배기 장치에서 고객이 변경을 요청한 배기 풍량은 얼마였어?')
    assert first['messages'][-1]['result']['mode']=='requested_change_value'
    result=send(c,'왜 변경안이 보류됐어?',cid=first['id'])['messages'][-1]['result']
    assert result['mode']=='requested_change_hold_reason'
    assert len(result['sources'])==1 and result['sources'][0]['date']==record['date']
    assert '시험 설비' in result['points'][0]['text'] and '도면' not in result['points'][0]['text']


def test_record_value_references_require_a_target_and_preserve_status(client):
    from work.v3.test_questions_trash import project
    c,_=client
    p=project(c,'가상 배터리 이송 설비')
    agreed=meeting(c,p,'라인 속도는 70 m/min으로 합의했다.','2026-10-01')
    change(agreed,'라인 속도','70 m/min',review_state='확인됨')
    meeting(c,p,'고객은 라인 속도를 85 m/min으로 높여 달라고 요청했다.','2026-10-03')
    for question in ('전에 말한 기준값 좀 알려줘.','지금 적용하는 숫자는?','왜 변경안이 보류됐어?'):
        result=send(c,question)['messages'][-1]['result']
        assert result['kind']=='clarification' and '어느 프로젝트' in result['message']
        assert not result['points'] and not result['sources']
    first=send(c,p['name']+'에서 고객이 변경을 요청한 라인 속도는 얼마였어?')
    assert '85 m/min' in first['messages'][-1]['result']['points'][0]['text']
    follow=send(c,'지금 적용하는 숫자는?',cid=first['id'])['messages'][-1]['result']
    assert follow['values'][0]['value']=='70 m/min' and follow['sources']


def test_unit_only_followup_transfers_delivery_question_and_cutoff(client,monkeypatch):
    from work.v3.test_questions_trash import project

    monkeypatch.setenv('B2_CHAT_GENERAL','1')
    c,_=client
    p1=project(c,'온유 조립 장비 1호기')
    p2=project(c,'하람 조립 장비 2 호기')
    p3=project(c,'가람 조립 장비 2호기')
    for p,day in ((p1,'2026-12-01'),(p2,'2026-12-08'),(p3,'2026-12-15')):
        row=meeting(c,p,f'장비 납품일은 {day}로 합의했다.','2026-11-01')
        change(row,'장비 납품일',day)
    newer=meeting(c,p2,'장비 납품일은 2026-12-21로 변경하기로 합의했다.','2026-11-20')
    change(newer,'장비 납품일','2026-12-21')

    thread=send(c,'온유 2026-11-10 기준 납품일은 언제야?')
    assert thread['messages'][-1]['result']['values'][0]['value']=='2026-12-01'
    thread=send(c,'그럼 2호기는?',cid=thread['id'])
    choice=thread['messages'][-1]
    assert choice['result']['kind']=='clarification'
    assert {p['id'] for p in choice['result']['projects']}=={p2['id'],p3['id']}
    response=c.post('/api/conversations/questions',json={'conversation_id':thread['id'],
                    'choice_message_id':choice['id'],'project_id':p2['id']})
    assert response.status_code==202,response.text
    selected=response.json()['messages'][-1]
    assert selected['selection']['id']==p2['id']
    assert selected['result']['values'][0]['value']=='2026-12-08'
    assert {source['project_id'] for source in selected['result']['sources']}=={p2['id']}
    assert '2026-11-10' in selected['result']['notice']
    returned=send(c,'그러면 1 호기도?',cid=thread['id'])['messages'][-1]['result']
    assert returned['values'][0]['value']=='2026-12-01'
    named=send(c,'하람 쪽은?',cid=thread['id'])['messages'][-1]['result']
    assert named['values'][0]['value']=='2026-12-08'
    assert '2026-11-10' in named['notice']
    current=send(c,'하람 2호기 지금 납품일은 언제야?',cid=thread['id'])['messages'][-1]['result']
    assert current['values'][0]['value']=='2026-12-21'


def test_registered_field_keeps_project_despite_equipment_alias(client):
    from work.v3.test_questions_trash import project,event
    c,_=client
    a=project(c,'푸른제약 충전라인');b=project(c,'충전 설비 개선')
    m=meeting(c,a,'충전 중량은 320 g이다.')
    e=event(m,'weight','합의','320 g');e['title']='충전 중량'
    with w.connect() as db:
        w.save(db,'change_event',e);actor=w.read(db,'person','team1')
        previous={'question':'온도는?','context':{'project_ids':[a['id']],'subject':'온도'},'job':{'result':{'kind':'clarification'}}}
        ctx=conversations.resolve_question(w,db,actor,'충전 중량은?',previous)
        assert ctx['project_ids']==[a['id']] and ctx['subject']=='충전 중량'
        assert '온도' not in ctx['query']
        explicit=conversations.resolve_question(w,db,actor,b['name']+' 충전 중량은?',previous)
        assert explicit['project_ids']==[b['id']]
        by_code=conversations.resolve_question(w,db,actor,b['id']+' 충전 중량은?',previous)
        assert by_code['project_ids']==[b['id']]
        selected=conversations.resolve_question(w,db,actor,'충전 중량은?',previous,b['id'])
        assert selected['project_ids']==[b['id']]
        # An unrelated new field must not become the old field automatically.
        ctx=conversations.resolve_question(w,db,actor,'보증 기간은?',previous)
        assert '충전 중량' not in ctx['query'] and '온도' not in ctx['query']


def test_field_resolution_does_not_override_other_project_request(client):
    from work.v3.test_questions_trash import project,event
    c,_=client;a=project(c,'푸른제약 코팅라인');b=project(c,'새별 코팅라인')
    m=meeting(c,a,'코팅 폭은 500 mm이다.');meeting(c,b,'코팅 폭은 600 mm이다.')
    e=event(m,'width','합의','500 mm');e['title']='코팅 폭'
    with w.connect() as db:
        w.save(db,'change_event',e);actor=w.read(db,'person','team1')
        previous={'question':'푸른제약 코팅 폭은?', 'context':{'query':'코팅 폭은?','project_ids':[a['id']],'subject':'코팅 폭'},
            'job':{'result':{'sources':[{'project_id':a['id'],'meeting_id':m['id']}]}}}
        ctx=conversations.resolve_question(w,db,actor,'다른 프로젝트도 코팅 폭 논의했어?',previous)
        assert ctx['project_ids']==[b['id']]


def test_field_context_does_not_restore_revoked_project(client):
    from work.v3.test_questions_trash import project,event
    from work.v3.conversation_context import field_project
    c,_=client;p=project(c,'보안 설비',members=['team1']);m=meeting(c,p)
    e=event(m,'private','합의','320 g');e['title']='충전 중량'
    with w.connect() as db:
        w.save(db,'change_event',e);actor=w.read(db,'person','team2')
        previous={'context':{'project_ids':[p['id']]},'job':{'result':{}}}
        assert field_project(w,db,actor,'충전 중량은?',previous) is None


@pytest.mark.parametrize('state',['done','failed'])
def test_empty_answer_keeps_explicit_project_across_new_topics(client,state):
    from work.v3.test_questions_trash import project
    c,_=client;a=project(c,'다래소재 세척 장비');b=project(c,'모아전자 검사 장비')
    prev={'state':state,'question':'다래소재 세정제 변경 결론 났어?',
          'context':{'project_id':a['id'],'project_ids':[a['id']],'query':'세정제 변경 결론 났어?',
                     'exploration':{'pinned_id':a['id']}},
          'job':{'result':{'kind':'documents','answerable':False,'sources':[]}}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        ctx=conversations.resolve_question(w,db,actor,'지금 진행 못 하는 원인이 뭔데?',prev)
        assert ctx['project_ids']==[a['id']] and ctx['project_id']==a['id']
        assert ctx['exploration']['pinned_id']==a['id']
        prev['context']=ctx
        ctx=conversations.resolve_question(w,db,actor,'온도 센서 쪽 할 일은?',prev)
        assert ctx['project_ids']==[a['id']] and ctx['query']=='온도 센서 쪽 할 일은?'
        explicit=conversations.resolve_question(w,db,actor,'모아전자 납품일은?',prev)
        assert explicit['project_ids']==[b['id']]
        broad=conversations.resolve_question(w,db,actor,'전체 프로젝트 납품일은?',prev)
        assert set(broad['project_ids'])=={a['id'],b['id']}
        unknown=conversations.resolve_question(w,db,actor,'은하위성 추진기 프로젝트 납품일은?',prev)
        assert unknown.get('clarify')
        fresh=conversations.resolve_question(w,db,actor,'온도 센서 쪽 할 일은?')
        assert set(fresh['project_ids'])=={a['id'],b['id']}


def test_kept_project_is_not_replaced_after_permission_loss(client):
    from fastapi import HTTPException
    from work.v3.test_questions_trash import project
    c,_=client;a=project(c,'보안 장비',members=['team1']);project(c,'공개 장비')
    prev={'state':'failed','context':{'project_id':a['id'],'project_ids':[a['id']]},'job':{}}
    with w.connect() as db:
        actor=w.read(db,'person','team2')
        with pytest.raises(HTTPException):
            conversations.resolve_question(w,db,actor,'진행 못 하는 원인은?',prev)


def test_interpreted_topic_survives_reason_followup_without_registered_field(client):
    from work.v3.test_questions_trash import project
    c,_=client;p=project(c,'아람테크 시험 장비');other=project(c,'새별 시험 장비')
    q='10월 5일 기준 압력을 상향하자는 제안, 결말이 뭐야?'
    source={'project_id':p['id'],'meeting_id':'m','query_scope':{'content_meaning':{
        'terms':['압력을','상향하자는','제안'],'purpose':'decision'}}}
    previous={'state':'done','question':q,'context':{'query':q,'subject':'','project_id':p['id'],'project_ids':[p['id']],
        'time_scope':{'mode':'as_of','start':None,'end':'2026-10-05'}},
        'job':{'result':{'answerable':True,'sources':[source],'points':[{'text':'존재하지 않는 허위 답변 999 kPa'}]}}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        context=conversations.resolve_question(w,db,actor,'왜 보류된 거야?',previous)
        assert not context.get('clarify') and context['project_ids']==[p['id']]
        assert context['subject']=='압력을 상향하자는 제안' and '왜 보류' in context['query']
        assert '999' not in context['query'] and context['time_scope']['end']=='2026-10-05'
        changed=conversations.resolve_question(w,db,actor,'온도 센서 쪽 할 일은?',previous)
        assert '상향' not in changed['query']
        different=conversations.resolve_question(w,db,actor,'왜 보류된 거야?',previous,other['id'])
        assert different.get('clarify') and '상향' not in different['query']


@pytest.mark.parametrize('terms', [['모델이 만든 항목'],[],['압력을','999']])
@pytest.mark.parametrize('topic_source',['interpretation','evidence'])
def test_interpreted_subject_must_come_from_previous_user_query(terms,topic_source):
    from work.v3.conversation_context import interpreted_subject
    previous={'state':'done','question':'압력을 높이는 건 결론 났어?',
        'context':{'project_ids':['p'],'query':'압력을 높이는 건 결론 났어?'},
        'job':{'result':{'answerable':True,'sources':[{'project_id':'p','query_scope':
            {'content_meaning':{'terms':terms}} if topic_source=='interpretation' else {'evidence_topic_terms':terms}}]}}}
    assert interpreted_subject(previous,['p'])==''


def test_cited_record_followups_keep_the_topic_and_apply_an_explicit_new_date(client,monkeypatch):
    from work.v3 import chat_interpreter, general_chat
    from work.v3.test_questions_trash import project
    from work.v17.retrieval import registered_document

    c,_=client
    monkeypatch.setenv('B2_CHAT_GENERAL','1')
    p=project(c,'한내기전 조립 장비')
    other=project(c,'해온테크 조립 장비')
    raw=meeting(c,p,'배기 필터 설치 변경은 자재 입고가 지연되어 보류했다.','2026-09-11')
    doc=registered_document(raw)
    source={'project_id':p['id'],'meeting_id':doc['meeting_id'],'fingerprint':doc['fingerprint'],
            'line_ids':[raw['lines'][-1]['id']],'query_scope':{'evidence_topic_terms':['배기','필터는']}}
    previous={'state':'done','question':'배기 필터는 어떻게 하기로 했어?',
              'context':{'query':'배기 필터는 어떻게 하기로 했어?','project_id':p['id'],
                         'project_ids':[p['id']],'time_scope':{'mode':'as_of','start':None,'end':'2026-09-15'}},
              'job':{'result':{'kind':'documents','answerable':True,'sources':[source]}}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        cases=[
            ('왜 그때 변경을 미뤘어?', '2026-09-15', '보류'),
            ('그러다가 24일에는 뭘로 합의했어?', '2026-09-24', '합의'),
            ('그 필터는 결국 실제로 설치됐어?', '2026-09-15', '설치'),
            ('그 필터는 실제로 시행했어?', '2026-09-15', '시행'),
        ]
        for question, end, verb in cases:
            ctx=conversations.resolve_question(w,db,actor,question,previous)
            assert ctx.get('record_followup') and ctx['project_ids']==[p['id']]
            assert ctx['subject']=='배기 필터' and verb in ctx['query'] and ctx['time_scope']['end']==end
            assert not chat_interpreter.needs_interpreter(w,db,actor,question,ctx,previous)
            assert not general_chat.candidate(question,[p,other],ctx,previous,[])
        changed=conversations.resolve_question(w,db,actor,'그 필터는 실제로 설치됐어?',previous,other['id'])
        assert changed['project_ids']==[other['id']] and not changed.get('record_followup')
        assert '배기 필터' not in changed['query'] and changed['time_scope'].get('end') is None
        independent='별개로 한내기전 프로젝트 포장 상자 단가가 얼마야?'
        fresh=conversations.resolve_question(w,db,actor,independent,previous)
        assert fresh['project_ids']==[p['id']] and not fresh.get('clarify')
        assert '포장 상자 단가' in fresh['query'] and '배기 필터' not in fresh['query']
        assert fresh['time_scope'].get('end') is None
        assert not chat_interpreter.needs_interpreter(w,db,actor,independent,fresh,previous)
        source['fingerprint']='obsolete'
        stale=conversations.resolve_question(w,db,actor,'그 필터는 실제로 설치됐어?',previous)
        assert not stale.get('record_followup')


def test_schedule_reason_uses_named_project_and_only_carries_the_cited_field(client):
    from work.v3.test_questions_trash import project
    from work.v17.retrieval import registered_document

    c,_=client
    a=project(c,'한내기전 조립 장비')
    b=project(c,'해온테크 조립 장비')
    raw=meeting(c,a,'출하일을 2026-10-21로 합의했다.','2026-09-11')
    doc=registered_document(raw)
    source={'project_id':a['id'],'meeting_id':doc['meeting_id'],'fingerprint':doc['fingerprint'],
            'line_ids':[raw['lines'][-1]['id']]}
    previous={'state':'done','question':'출하일은 언제로 합의했어?',
              'context':{'query':'출하일은 언제로 합의했어?','project_id':a['id'],'project_ids':[a['id']],
                         'time_scope':{'mode':'as_of','start':None,'end':'2026-09-15'}},
              'job':{'result':{'kind':'documents','answerable':True,'sources':[source]}}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        question='해온테크 건은 왜 날짜가 달라졌던 거야?'
        ctx=conversations.resolve_question(w,db,actor,question,previous)
        assert ctx.get('record_followup') and ctx['project_ids']==[b['id']]
        assert ctx['query']=='출하일이 왜 바뀌었어?' and ctx['time_scope']['mode']=='current'
        previous['context']['query']='출하일과 검수일은 언제였어?'
        assert not conversations.resolve_question(w,db,actor,question,previous).get('record_followup')
        previous['context']['query']='출하일은 언제로 합의했어?'
        source['fingerprint']='obsolete'
        assert not conversations.resolve_question(w,db,actor,question,previous).get('record_followup')


def test_bare_completion_followup_uses_only_the_cited_prior_topic(client):
    from work.v3.test_questions_trash import project
    from work.v17.retrieval import registered_document

    c,_=client
    p=project(c,'산들 정렬 설비')
    meeting_row=meeting(c,p,'센서 편차 검증은 10월 첫째 주에 시행하자고 제안했다.','2026-09-21')
    doc=registered_document(meeting_row)
    source={'project_id':p['id'],'meeting_id':doc['meeting_id'],'fingerprint':doc['fingerprint'],
            'line_ids':[meeting_row['lines'][-1]['id']],
            'query_scope':{'evidence_topic_terms':['센서','편차','검증은']}}
    question='센서 편차 검증은 언제 하자고 했어?'
    previous={'state':'done','question':question,
              'context':{'query':question,'project_id':p['id'],'project_ids':[p['id']]},
              'job':{'result':{'kind':'documents','answerable':True,'sources':[source]}}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        context=conversations.resolve_question(w,db,actor,'그러면 끝난 거야?',previous)
        assert context['query']=='센서 편차 검증 완료됐어?' and context['record_followup']
        source['fingerprint']='obsolete'
        context=conversations.resolve_question(w,db,actor,'그러면 끝난 거야?',previous)
        assert context['clarify'] and not context.get('record_followup')


def test_named_qa_switch_reuses_the_cited_schedule_field(client):
    from work.v3.test_questions_trash import project
    from work.v17.retrieval import registered_document

    c,_=client
    current=project(c,'서진 조립 설비')
    other=project(c,'동온 검사 설비')
    meeting_row=meeting(c,current,'현장 인수 시험은 2026-10-19로 합의했다.','2026-09-21')
    doc=registered_document(meeting_row)
    source={'project_id':current['id'],'meeting_id':doc['meeting_id'],'fingerprint':doc['fingerprint'],
            'line_ids':[meeting_row['lines'][-1]['id']]}
    question='서진 현장 인수 시험은 언제로 정했어?'
    previous={'state':'done','question':question,
              'context':{'query':question,'project_id':current['id'],'project_ids':[current['id']]},
              'job':{'result':{'kind':'documents','mode':'recorded_schedule','schedule_subject':'현장 인수 시험',
                               'answerable':True,'sources':[source]}}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        context=conversations.resolve_question(w,db,actor,'동온 쪽은?',previous)
        assert context['project_ids']==[other['id']] and context['record_followup']
        assert context['query']=='현장 인수 시험은 언제로 정했어?'
        source['fingerprint']='obsolete'
        context=conversations.resolve_question(w,db,actor,'동온 쪽은?',previous)
        assert not context.get('record_followup')


@pytest.fixture(autouse=True)
def isolated_chat_database(tmp_path, monkeypatch):
    monkeypatch.setattr(w, 'DB', tmp_path/'chat.sqlite3')
    monkeypatch.setattr(w, 'FILES', tmp_path/'files')
    monkeypatch.setattr(questions, 'JOBS', {})


@pytest.mark.parametrize('question,words,is_new',[
    ('토크는 얼마로 하기로 했지?',['토크는'],True),
    ('도장 색상은 왜 바뀌었어?',['도장'],True),
    ('냉각수 유량은 얼마야?',['냉각수','유량은'],True),
    ('진동 진폭은 왜 커졌어?',['진동','진폭은'],True),
    ('그럼 베어링 수명은?',['베어링'],True),
    ('왜 그랬어?',[],False),
    ('언제 바뀐 거야?',['언제'],False),
    ('그 요청은 왜 보류했어?',['요청은'],False),
    ('그건 누가 해?',['그건'],False),
    ('언제까지야?',['언제까지야'],False),
    ('그 일은 끝났어?',['그','일은'],False),
    ('그 업무는 완료됐어?',['그','업무는'],False),
    ('그 업무는 완료됐어?',['업무는'],False),
    ('해당 작업은 언제까지야?',['작업은'],False),
    ('그건 냉각수 유량은 얼마야?',['냉각수','유량은'],True),
])
def test_content_followup_selects_current_target_without_rewriting_question(client,monkeypatch,question,words,is_new):
    from work.v3.test_questions_trash import project
    from work.v3 import chat_interpreter as language,chat_model
    c,_=client;p=project(c,'다래 시험 장비');other=project(c,'모아 시험 장비')
    monkeypatch.setenv('B2_CHAT_CONTENT_MODEL','1')
    previous={'state':'done','question':'압력 변경 결과는?',
        'context':{'query':'압력 변경 결과는?','subject':'압력','project_id':p['id'],'project_ids':[p['id']],
                   'time_scope':{'mode':'as_of','start':None,'end':'2026-10-05'}},
        'job':{'result':{'kind':'documents','answerable':True,'points':[{'text':'없는 사실 999 kPa'}],'sources':[]}}}
    calls=[]
    def select(_w,request):
        calls.append(request)
        assert request.payload['question']==question
        assert '999' not in str(request.payload) and other['id'] not in str(request.payload)
        return {'words':words}
    monkeypatch.setattr(chat_model,'complete',select)
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        pending=conversations.resolve_question(w,db,actor,question,previous)
        assert pending['query']==question and pending['topic_followup']['subject']=='압력'
        assert language.needs_interpreter(w,db,actor,question,pending,previous)
        raw=language.infer(w,language.payload_for(w,db,actor,question,previous))
        # Even irrelevant scope fields cannot redirect a topic-only decision.
        raw.update(scope='all',projects=[other['id']])
        context,result=language.execute(w,db,actor,question,raw,previous)
    assert len(calls)==1 and result is None and context['project_ids']==[p['id']]
    if is_new:
        assert context['query']==question and context['subject']==''
        assert not context['time_scope'].get('end')
    else:
        assert '압력' in context['query'] and question in context['query']
        assert context['time_scope']['end']=='2026-10-05'
    assert '999' not in context['query']


@pytest.mark.parametrize('raw',[
    {'words':['가짜대상']}, {'words':['토크는'],'project_id':'hidden'}, {'words':[1]},
])
def test_topic_selection_cannot_invent_words_or_scope(client,monkeypatch,raw):
    from work.v3 import chat_interpreter as language,chat_model
    monkeypatch.setattr(chat_model,'complete',lambda *a,**kw:raw)
    with pytest.raises(ValueError):
        language.infer(w,{'question':'토크는 얼마야?','topic_followup':{'subject':'압력'}})


@pytest.mark.parametrize('question',['그건 누가 해?','그 일은 끝났어?','그 업무는 완료됐어?'])
@pytest.mark.parametrize('has_previous',[False,True])
def test_task_reference_without_established_subject_asks_for_task(client,question,has_previous):
    from work.v3.test_questions_trash import project
    c,_=client;p=project(c,'푸른 검사장비')
    meeting(c,p,'배선 검토는 이지훈이 맡는다.\n센서 교정은 박하늘이 맡는다.')
    previous={'state':'done','question':'어떤 업무가 있어?',
        'context':{'query':'어떤 업무가 있어?','project_id':p['id'],'project_ids':[p['id']]},
        'job':{'result':{'answerable':True,'points':[],'sources':[]}}} if has_previous else None
    with w.connect() as db:
        context=conversations.resolve_question(w,db,w.read(db,'person','team1'),question,previous,p['id'])
    assert '어떤 항목이나 업무' in context.get('clarify','') and not context['subject']


def test_topic_selection_rechecks_project_access_after_model(client,monkeypatch):
    from fastapi import HTTPException
    from work.v3.test_questions_trash import project
    from work.v3 import chat_interpreter as language
    c,_=client;p=project(c,'보안 설비',members=['team1']);project(c,'공개 설비')
    monkeypatch.setenv('B2_CHAT_CONTENT_MODEL','1')
    previous={'state':'done','context':{'query':'압력 변경은?','subject':'압력','project_id':p['id'],'project_ids':[p['id']]},'job':{}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        assert language.payload_for(w,db,actor,'토크는 얼마야?',previous)['topic_followup']
        p['members']=[];w.save(db,'project',p)
        with pytest.raises(HTTPException):
            language.execute(w,db,actor,'토크는 얼마야?',language.Plan(action='search',topic_words=['토크는']).model_dump(),previous)


@pytest.mark.parametrize('timeout',[False,True])
def test_topic_switch_after_no_evidence_uses_async_api(client,monkeypatch,timeout):
    from work.v3.test_questions_trash import project
    from work.v3 import chat_model
    c,_=client;p=project(c,'다래 시험 장비');project(c,'별도 시험 장비')
    monkeypatch.setenv('B2_CHAT_CONTENT_MODEL','1')
    monkeypatch.setattr(question_policy,'quick_answer',lambda *a,**kw:None)
    captured=[]
    class Inline:
        def submit(self,fn,*args):fn(*args)
    monkeypatch.setattr(questions,'POOL',Inline())
    def no_evidence(_w,jid,*args):
        job=questions.JOBS[jid];captured.append((job['question'],job['scope_ids']))
        questions.update(jid,state='done',result={'kind':'documents','answerable':False,'points':[],'sources':[]})
    monkeypatch.setattr(questions,'answer_job',no_evidence)
    def select(_w,request):
        assert request.payload['question']=='토크는 얼마야?'
        if timeout:raise TimeoutError()
        return {'words':['토크는']}
    monkeypatch.setattr(chat_model,'complete',select)
    first=c.post('/api/conversations/questions',json={'question':'압력 변경 결과 알려줘','project_id':p['id']})
    assert first.status_code==202,first.text
    second=c.post('/api/conversations/questions',json={'question':'토크는 얼마야?','conversation_id':first.json()['id']})
    assert second.status_code==202,second.text
    message=second.json()['messages'][-1]
    assert message['state']=='done'
    if timeout:
        assert len(captured)==1 and message['result']['kind']=='clarification'
    else:
        assert captured[-1]==('토크는 얼마야?',[p['id']]) and len(captured)==2
        with w.connect() as db:
            saved=w.read(db,'ai_message',message['id'])
        assert saved['context']['query']=='토크는 얼마야?' and saved['context']['project_ids']==[p['id']]


@pytest.mark.parametrize('followup,mode,start,end',[
    ('10월 13일에는?','as_of',None,'2026-10-13'),
    ('그럼 10월 13일은?','as_of',None,'2026-10-13'),
    ('10월 13일 기준','as_of',None,'2026-10-13'),
    ('10월 13일 회의만 보여줘','meeting','2026-10-13','2026-10-13'),
    ('10월 회의록만','period','2026-10-01','2026-10-31'),
])
def test_date_followup_keeps_cutoff_but_explicit_records_override_it(client,followup,mode,start,end):
    from work.v3.test_questions_trash import project
    from work.v3.question_scope import in_scope
    c,_=client;p=project(c,'광학 시험 장비')
    older=meeting(c,p,'검사 주기는 0.8초이다.','2026-10-05')
    newer=meeting(c,p,'검사 주기는 0.6초로 변경했다.','2026-10-12')
    with w.connect() as db:
        actor=w.read(db,'person','team1');q='10월 8일 기준 검사 주기는 얼마였어?'
        first=conversations.resolve_question(w,db,actor,q,project_id=p['id'])
        previous={'question':q,'context':first,'job':{'result':{'answerable':False}}}
        context=conversations.resolve_question(w,db,actor,followup,previous)
    assert context['project_ids']==[p['id']]
    assert '검사 주기' in context['query'] if mode=='as_of' else context['query']==followup
    assert context['time_scope']=={'mode':mode,'start':start,'end':end}
    expected=[] if mode=='meeting' else [older['id'],newer['id']]
    assert [m['id'] for m in [older,newer] if in_scope(m,context['time_scope'])]==expected


def setup_chat(c, monkeypatch):
    p, a, b, d = speed_history(c)
    captured = []
    def quick(w, db, ps, actor, q, pid, plan):
        captured.append((q, pid, plan))
        doc = registered_document(w.read(db, 'meeting', d['id']))
        source = {k: v for k, v in doc.items() if k != 'body'} | {
            'id': 'S1', 'project_name': p['name'], 'line_ids': [d['lines'][-1]['id']], 'text': d['lines'][-1]['text']}
        return {'kind': 'documents', 'points': [{'project_id': p['id'], 'project_name': p['name'],
            'text': '135 m/min으로 합의했습니다.', 'sources': ['S1']}], 'sources': [source]}
    monkeypatch.setattr(question_policy, 'quick_answer', quick)
    return p, d, captured


def send(c, q, p=None, cid=None):
    response = c.post('/api/conversations/questions', json={'question': q, 'project_id': p, 'conversation_id': cid})
    assert response.status_code == 202, response.text
    return response.json()


def test_project_wide_questions_keep_project_but_find_other_issues(client, monkeypatch):
    from work.v3.test_questions_trash import project

    c, _ = client
    selected, _, _ = setup_chat(c, monkeypatch)
    other = project(c, '다른 조립기')
    empty = project(c, '기록 없는 검사기')
    hidden = project(c, '비공개 생산기', members=['team1'])
    recorded = meeting(c, selected, '공압 배관 누설이 발견됐다.\n안전 커버 재질은 추후 결정한다.\n'
                       '고객 반입 계획이 정해지지 않아 납품일 변경을 확정할 수 없다.', '2026-11-15')
    meeting(c, selected, '공압 배관 도면을 공유했다.\n안전 커버 재질은 금속으로 확정했다.\n'
            '장비 납품일 변경 보류를 해소했다.', '2026-11-18')
    meeting(c, selected,
            '논의 내용\n납품 승인 서류는 아직 미제출 상태다.\n안전 센서 배치는 재검토가 필요하다.\n'
            '제어기 입력 오류가 발생하지 않았다.\n결정 사항\n안전 센서 배치는 회의 중 확정했다.', '2026-11-19')
    meeting(c, other, '시운전 일정은 미확정이다.', '2026-11-21')
    meeting(c, hidden, '레시피 입력 오류가 발견됐다.', '2026-11-22')
    c.post('/api/demo-login',json={'username':'team2'}).raise_for_status()

    thread = send(c, '합의한 내용 중에 가장 최근 압연속도를 알려줘', selected['id'])
    cid = thread['id']
    assert '135 m/min' in str(thread['messages'][-1]['result'])

    for question in ('현재 프로젝트에서 문제점이 뭐지?', '그 프로젝트에서는 아직 남은 이슈가 뭐야?',
                     '어디서 막히고 있어?', '주요 리스크 알려줘'):
        message = send(c, question, cid=cid)['messages'][-1]
        result = message['result']
        assert result['mode']=='project_issues' and result['searched_projects']==1
        assert {point['project_id'] for point in result['points']}=={selected['id']}
        assert '공압 배관 누설' in str(result['points']) and '납품 승인 서류' in str(result['points'])
        assert all(term not in str(result['points']) for term in
                   ('압연 속도', '안전 커버', '시운전', '안전 센서', '제어기 입력 오류', '납품일 변경'))
        source = next(item for item in result['sources'] if item['date']==recorded['date'])
        proof = c.get(f'/api/conversations/{cid}/messages/{message["id"]}/sources/{source["id"]}')
        assert proof.status_code==200 and '공압 배관 누설' in str(proof.json()['lines'])

    overview = send(c, '지금 진행 상황은 어때?', cid=cid)['messages'][-1]['result']
    assert overview['mode']=='project_summary' and overview['searched_projects']==1
    all_projects = send(c, '전체 프로젝트의 남은 이슈 알려줘', cid=cid)['messages'][-1]['result']
    assert {point['project_id'] for point in all_projects['points']}=={selected['id'],other['id']}
    assert '레시피 입력 오류' not in str(all_projects)
    clarification = send(c, '현재 프로젝트 문제점은 뭐야?')['messages'][-1]['result']
    assert clarification['kind']=='clarification'
    assert {p['id'] for p in clarification['projects']}=={selected['id'],other['id'],empty['id']}
    no_records = send(c, '현재 프로젝트의 문제점은 뭐야?', empty['id'])['messages'][-1]['result']
    assert not no_records['answerable'] and '등록된 회의록이 없어서' in no_records['message']


def test_find_project_by_new_numeric_value_requires_an_agreed_change(client):
    from work.v3.test_questions_trash import project

    c, _ = client
    matched = project(c, '나래 압연 설비')
    other = project(c, '새솔 압연 설비')
    hidden = project(c, '비공개 설비', members=['team1'])
    original = '압연 속도를 120 m/min에서 135.0 m/min으로 변경하기로 합의했다.'
    meeting(c, matched, original, '2026-11-24')
    meeting(c, other, '압연 속도를 135 m/min에서 160 m/min으로 변경하기로 합의했다.', '2026-11-25')
    meeting(c, other, '압연 속도를 135 m/min으로 변경해 달라고 요청했다.', '2026-11-26')
    meeting(c, hidden, original, '2026-11-27')
    c.post('/api/demo-login', json={'username':'team2'}).raise_for_status()

    for query in ('압연속도 135로 최근에 변경된 프로젝트 뭐야?',
                  '프로젝트 이름은 기억 안 나는데 압연 속도 135 m / min로 변경된 프로젝트 어디야?'):
        thread = send(c, query)
        message = thread['messages'][-1]
        result = message['result']
        assert result['mode'] == 'confirmed_value_projects'
        assert [point['project_id'] for point in result['points']] == [matched['id']]
        sid = result['sources'][0]['id']
        proof = c.get(f"/api/conversations/{thread['id']}/messages/{message['id']}/sources/{sid}")
        assert proof.status_code == 200
        assert any(line['text'] == original and line['id'] in proof.json()['highlight'] for line in proof.json()['lines'])

    wrong_unit = send(c, '압연 속도 135 rpm으로 변경된 프로젝트 뭐야?')['messages'][-1]['result']
    assert not wrong_unit['answerable'] and not wrong_unit['sources']
    meeting(c, other, '압연 속도를 135 rpm으로 변경하기로 합의했다.', '2026-11-29')
    ambiguous = send(c, '압연 속도 135로 변경된 프로젝트 뭐야?')['messages'][-1]['result']
    assert ambiguous['kind'] == 'clarification' and not ambiguous['sources']


def test_project_summary_combines_agreement_discussion_and_followups(client):
    from work.v3.test_questions_trash import project

    c, _ = client
    p = project(c, '미래소재 코팅라인 4호기')
    records = [
        ('2026-11-16', '생산 운전 속도를 100 m/min으로 확정했다.'),
        ('2026-11-20', '가장자리 편차를 줄이기 위해 가이드를 보완했다.'),
        ('2026-11-26', '코팅 폭 790 mm 변경에 합의했다.\n양산 확인서를 12월 10일까지 공유한다.'),
    ]
    ids = {meeting(c, p, text, day)['id'] for day,text in records}
    thread = send(c, '미래소재 프로젝트 요약해줘')
    reply = send(c, '각각의 회의록 요약이 아니라 전체 요약해줘', cid=thread['id'])
    result = reply['messages'][-1]['result']
    assert result['mode'] == 'project_summary'
    assert [point['text'].splitlines()[0] for point in result['points']] == ['합의·결정','주요 논의·진행','후속 조치']
    assert '790 mm' in result['points'][0]['text']
    assert '가이드' in result['points'][1]['text']
    assert '양산 확인서' in result['points'][2]['text']
    proofs = [c.get(f"/api/conversations/{reply['id']}/messages/{reply['messages'][-1]['id']}/sources/{source['id']}").json()
              for source in result['sources']]
    assert {proof['meeting_id'] for proof in proofs} == ids


def test_advice_and_cost_use_the_requested_decision_instead_of_unrelated_records(client, monkeypatch):
    from types import SimpleNamespace
    from work.v3 import chat_model, project_records
    from work.v3.test_questions_trash import project

    c, _ = client
    monkeypatch.setenv('B2_CHAT_GENERAL', '1')
    monkeypatch.setenv('B2_CHAT_SIMILAR_CASES', '1')
    monkeypatch.setattr(questions,'POOL',SimpleNamespace(submit=lambda fn,*args:fn(*args)))
    monkeypatch.setattr(chat_model.LocalModel,'generate_text',lambda *args:'문제의 발생 조건과 시험 기록을 비교해 보세요.')
    p = project(c, '나래 포장라인')
    meeting(c, p, '카메라 비용은 50만 원으로 합의했다.')
    for query in ('두께 편차가 큰데 메인 롤 재연마 해도 될까?', '롤 직경 변경해도 큰 문제 없을까?'):
        result = send(c, query)['messages'][-1]['result']
        assert result['mode'] == 'similar_cases'
        assert not result['answerable'] and not result['sources']
    thread = send(c, '포장 완충재는 몇미리로 해야할까?')
    assert thread['messages'][-1]['result']['mode'] == 'similar_case_details'
    result = send(c, '40미리 이상이면 비용을 얼마나 더 청구할까?', cid=thread['id'])['messages'][-1]['result']
    assert result['mode'] == 'price_estimate_inputs'
    assert '단가' in result['message'] and not result['sources']
    assert project_records.price_estimate('이미 비용을 얼마 청구했어?') is None


def test_cross_project_recurrence_and_recorded_priority(client):
    from work.v3.test_questions_trash import project

    c, _ = client
    first = project(c, '가상 조립 장비')
    second = project(c, '가상 검사 장비')
    third = project(c, '가상 도장 장비')
    hidden = project(c, '비공개 건조 장비', members=['team1'])
    meeting(c, first, '이송 벨트 파손이 발생했다.', '2025-11-18')
    meeting(c, first, '이송벨트 파손이 재발했다.', '2025-11-19')
    meeting(c, second, '이송 벨트(반송 벨트)', '2025-11-17')
    meeting(c, second, '점검 결과, 반송 벨트가 부서졌다.', '2025-11-20')
    meeting(c, second, '결정 사항\n반송 벨트 파손 문제를 해결했다.', '2025-12-01')
    meeting(c, second, '논의 내용\n이송 벨트 변형이 발견됐다.', '2025-12-02')
    meeting(c, third, '이송 벨트 파손이 발생할 경우 담당자가 확인한다.', '2025-11-22')
    meeting(c, hidden, '이송 벨트 파손이 발견됐다.', '2025-11-24')
    meeting(c, first, '추가 확인\n비상 정지 회로 점검이 필요하며 최우선이다.\n'
            '안전 덮개 확인이 필요하다. 기한은 2026-11-25이다.', '2026-11-21')
    c.post('/api/demo-login',json={'username':'team2'}).raise_for_status()

    thread = send(c, '이 프로젝트 문제점이 뭐야?', first['id'])
    recurring = send(c, '2025년 11월 프로젝트 간 공통으로 나온 문제 알려줘', cid=thread['id'])
    result = recurring['messages'][-1]['result']
    assert result['searched_projects']==3 and result['mode']=='recurring_issues'
    assert {point['project_id'] for point in result['points']}=={first['id'],second['id']}
    assert len(result['sources'])==3
    alias_source = next(source for source in result['sources'] if source['date']=='2025-11-17')
    message_id = recurring['messages'][-1]['id']
    proof = c.get(f'/api/conversations/{thread["id"]}/messages/{message_id}/sources/{alias_source["id"]}')
    assert proof.status_code==200
    data = proof.json()
    assert any(line['id'] in data['highlight'] and '이송 벨트(반송 벨트)' in line['text'] for line in data['lines'])

    remaining = send(c, '그중 아직 해결 안 된 건?', cid=thread['id'])['messages'][-1]['result']
    assert remaining['mode']=='recurring_issue_status'
    assert {point['project_id'] for point in remaining['points']}=={first['id']}
    assert '재발' in str(remaining['points'])
    meeting(c, first, '후속 조치\n이송 벨트 파손 조치 기한은 2025-12-07이다.', '2025-12-01')
    meeting(c, first, '후속 조치\n이송 벨트 파손 조치 기한은 2025-12-09이다.', '2025-12-02')
    meeting(c, second, '후속 조치\n반송 벨트 파손 조치는 최우선이다.', '2025-11-25')
    next_task = send(c, '그중 뭐부터 챙겨야 해?', cid=thread['id'])['messages'][-1]['result']
    assert next_task['mode']=='recurring_issue_priority'
    assert {point['project_id'] for point in next_task['points']}=={first['id']}
    assert '2025-12-09' in str(next_task['points']) and '2025-12-07' not in str(next_task['points'])
    assert {source['date'] for source in next_task['sources']}=={'2025-12-02','2025-11-19'}
    meeting(c, first, '후속 조치\n이송 벨트 파손 조치 담당자는 서예진이고 기한은 2025-12-10이다.', '2025-12-02')
    meeting(c, first, '후속 조치\n이송 벨트 파손 조치 기한은 2025-12-10이다.', '2025-12-03')
    details = send(c, '그건 누가 언제까지 해야 해?', cid=thread['id'])['messages'][-1]['result']
    assert details['mode']=='recurring_issue_assignment'
    assert '담당자 서예진' in str(details['points']) and '조치 기한 2025-12-10' in str(details['points'])
    meeting(c, first, '후속 조치\n이송 벨트 파손 조치 담당자는 김유린이다.', '2025-12-02')
    owner = send(c, '그 일 담당자만 알려줘', cid=thread['id'])['messages'][-1]['result']
    assert '같은 날 기록이 달라 확인 필요' in str(owner['points'])
    assert '2025-12-10' not in str(owner['points']) and len(owner['sources'])==2
    meeting(c, first, '후속 조치\n이송 벨트 파손 조치 기한은 미정이다.', '2025-12-03')
    no_date = send(c, '그중 기한이 가장 빠른 건?', cid=thread['id'])['messages'][-1]['result']
    assert '기한을 찾지 못했어요' in no_date['message'] and '2025-12-09' not in str(no_date['points'])
    resolved = send(c, '그중 해결된 건 뭐야?', cid=thread['id'])['messages'][-1]['result']
    assert {point['project_id'] for point in resolved['points']}=={second['id']}
    assert '파손 문제를 해결했다' in str(resolved['points']) and '변형' not in str(resolved['points'])
    meeting(c, second, '반송 벨트 파손이 재발했다.', '2025-12-01')
    conflict = send(c, '그중 아직 남은 건?', cid=thread['id'])['messages'][-1]['result']
    assert '해결 확인 0건' in conflict['message'] and '현재 상태 미확인 1건' in conflict['message']
    related = [point for point in conflict['points'] if point['project_id']==second['id']]
    assert len(related)==2 and all('같은 날짜에 발생과 해결이 모두 기록됨' in point['text'] for point in related)

    priority = send(c, '이 프로젝트에서 먼저 처리할 일은 뭐야?', first['id'])['messages'][-1]['result']
    assert priority['mode']=='issue_priority'
    assert '최우선' in priority['message'] and '비상 정지 회로' in str(priority['points'])
    assert '안전 덮개' not in str(priority['points'])


@pytest.mark.parametrize('scenario',['two','three','changed_source'])
def test_other_side_validates_original_pair_and_uses_latest_record(client,monkeypatch,scenario):
    from work.v3.test_questions_trash import project
    from work.v3.topic_search import source_for
    from work.v17.retrieval import document_lines

    c,_=client
    p=project(c,'서해 열처리 장비')
    earlier='주 히터 전압은 220 V로 합의했다. 보조 히터 전압은 48 V로 합의했다.'
    if scenario=='three':
        earlier+=' 예비 히터 전압은 36 V로 합의했다.'
    first=meeting(c,p,earlier,'2026-09-01')
    latest=meeting(c,p,'주 히터 전압은 240 V로 변경 합의했다. 보조 히터 전압은 48 V를 유지한다.','2026-09-15')
    def quick(_w,db,ps,actor,q,scope,plan):
        document=registered_document(w.read(db,'meeting',first['id']))
        source=source_for(document,p,'S1',document_lines(document)[-1:],{
            'content_meaning':{'terms':['히터','전압은']}})
        return {'kind':'documents','answerable':True,'points':[{
            'text':'자동 설명에 적힌 값을 재사용하면 안 됩니다. 900 V', 'project_id':p['id'],'sources':['S1'],
        }],'sources':[source]}
    monkeypatch.setattr(question_policy,'quick_answer',quick)
    thread=send(c,'서해 히터 전압은 얼마야?',p['id'])
    thread=send(c,'보조 쪽',cid=thread['id'])
    send(c,'고마워',cid=thread['id'])
    if scenario=='changed_source':
        with w.connect() as db:
            row=w.read(db,'meeting',first['id'])
            row['deleted_at']=w.now()
            w.save(db,'meeting',row)

    thread=send(c,'그럼 다른 쪽도 알려줘',cid=thread['id'])
    message=thread['messages'][-1]
    result=message['result']
    if scenario!='two':
        assert result['kind']=='clarification' and not result['sources']
        return
    assert result['mode']=='paired_alternative'
    assert [point['text'] for point in result['points']]==['주 히터 전압은 240 V로 변경 합의했다.']
    proof=c.get(f"/api/conversations/{thread['id']}/messages/{message['id']}/sources/{result['sources'][0]['id']}")
    assert proof.status_code==200 and proof.json()['highlight']
    assert proof.json()['meeting_id']==latest['id']


def test_followup_uses_subject_and_project_but_not_generated_fact(client, monkeypatch):
    c, _ = client
    p, _, captured = setup_chat(c, monkeypatch)
    first = send(c, '현재 압연 속도는 얼마야?', p['id'])
    second = send(c, '왜 바뀐 거야?', cid=first['id'])
    assert len(second['messages']) == 2
    assert second['messages'][-1]['question'] == '왜 바뀐 거야?'
    assert captured[-1][1] == p['id']
    assert '압연 속도' in captured[-1][0]
    assert '135' not in captured[-1][0], 'A prior generated number is not injected as evidence'
    # History survives the question engine's in-memory cache being cleared.
    with questions.LOCK:
        questions.JOBS.clear()
    restored = c.get('/api/conversations/'+first['id']).json()
    assert len(restored['messages']) == 2
    assert restored['messages'][0]['result']['points']


def test_record_management_guidance_preserves_records_and_previous_query(client, monkeypatch):
    c, _ = client
    p, d, captured = setup_chat(c, monkeypatch)
    first = send(c, '현재 압연 속도는 얼마야?', p['id'])
    search_count = len(captured)
    with w.connect() as db:
        original = (w.read(db, 'project', p['id']), w.read(db, 'meeting', d['id']))
    for question, menu in (
        ('프로젝트 삭제해줘', '프로젝트 삭제'),
        ('이 회의록을 좀 지워 주세요.', '회의록 상세'),
        ('시점 검증 압연 설비 프로젝트 복원해 줄래?', '휴지통'),
    ):
        result = send(c, question, cid=first['id'])['messages'][-1]['result']
        assert result['mode'] == 'unsupported_action'
        assert menu in result['message'] and result['sources'] == []
    assert len(captured) == search_count
    with w.connect() as db:
        assert (w.read(db, 'project', p['id']), w.read(db, 'meeting', d['id'])) == original

    continued = send(c, '왜 바뀐 거야?', cid=first['id'])['messages'][-1]
    assert continued['result']['points']
    followup_searches = captured[search_count:]
    assert followup_searches
    assert all('압연 속도' in q and pid == p['id'] for q, pid, _ in followup_searches)


def test_followup_date_and_explicit_current_reset(client, monkeypatch):
    c, _ = client
    p, _, captured = setup_chat(c, monkeypatch)
    first = send(c, '2026-11-11 기준 압연 속도는 얼마야?', p['id'])
    send(c, '왜 그렇게 정했어?', cid=first['id'])
    assert captured[-1][2]['end'] == '2026-11-11'
    send(c, '그럼 현재는 얼마야?', cid=first['id'])
    assert captured[-1][2]['mode'] == 'current'
    assert captured[-1][2]['end'] is None
    send(c, '11월 11일에는 얼마였어?', cid=first['id'])
    assert captured[-1][2]['end'] == '2026-11-11'


def test_cutoff_followup_reuses_topic_from_registered_source(client):
    from work.v3.test_questions_trash import project
    c,_=client
    p=project(c,'푸른식품 포장라인')
    m=meeting(c,p,'밀봉 폭은 20 mm로 합의했다.','2026-08-12')
    previous={'state':'done','question':'푸른식품 밀봉 폭은 얼마야?',
        'context':{'query':'푸른식품 밀봉 폭은 얼마야?','project_ids':[p['id']]},
        'job':{'result':{'answerable':True,'sources':[{'project_id':p['id'],'meeting_id':m['id'],
            'query_scope':{'content_meaning':{'terms':['밀봉','폭은']}}}]}}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        context=conversations.resolve_question(w,db,actor,'2026년 8월 15일 기준으로는 어땠나요?',previous)
        assert '밀봉 폭' in context['query']
        assert context['project_ids']==[p['id']]
        assert context['time_scope']=={'mode':'as_of','start':None,'end':'2026-08-15'}


def test_remaining_projects_excludes_grounded_previous_project_switch(client):
    from work.v3.test_questions_trash import project
    c,_=client
    a,b,d=[project(c,name) for name in ('들꽃 설비','푸른 기계','바다 전극')]
    secret=project(c,'비공개 검사 설비')
    period={'mode':'as_of','start':None,'end':'2026-08-15'}
    with w.connect() as db:
        w.save(db,'project',dict(secret,pm='team2',members=['team2']))
        actor=w.read(db,'person','team1')
        old={'state':'done','question':'들꽃 납품일 언제야?',
             'context':{'query':'납품일 언제야?','subject':'납품일','project_id':a['id'],
                        'project_ids':[a['id']],'time_scope':period},
             'job':{'result':{'answerable':True,'sources':[{'project_id':a['id']}]}}}
        context=conversations.resolve_question(w,db,actor,'푸른은?',old)
        assert context['project_ids']==[b['id']]
        previous={**old,'context':context,'job':{'result':{'answerable':True,'sources':[{'project_id':b['id']}]}}}
        remaining=conversations.resolve_question(w,db,actor,'앞서 조회한 두 곳을 빼고 다른 프로젝트는요?',previous)
        assert remaining['project_ids']==[d['id']] and remaining['time_scope']==period
        assert '납품일' in remaining['query']
        unresolved=conversations.resolve_question(w,db,actor,'앞서 조회한 세 곳을 빼고 다른 프로젝트는요?',previous)
        assert unresolved['clarify']


def test_new_attribute_does_not_reuse_old_topic(client, monkeypatch):
    c, _ = client
    p, _, captured = setup_chat(c, monkeypatch)
    first = send(c, '현재 압연 속도는 얼마야?', p['id'])
    send(c, '보증 기간은 얼마야?', cid=first['id'])
    assert '압연 속도' not in captured[-1][0]
    # Starting a new conversation never inherits the previous project's subject.
    fresh = send(c, '프로젝트 찾아줘')
    assert fresh['id'] != first['id']
    assert captured[-1][0] == '프로젝트 찾아줘'


def test_content_project_switch_survives_chat_memory(client,monkeypatch):
    from work.v3.test_questions_trash import project
    from work.v3 import chat_interpreter
    c,_=client;p,_,_=setup_chat(c,monkeypatch)
    other=project(c,'해든배터리 코팅라인')
    first=send(c,'현재 압연 속도는 얼마야?',p['id'])
    with w.connect() as db:
        prev=w.read(db,'ai_message',first['messages'][-1]['id']);actor=w.read(db,'person','team1')
        prev['context']['chat_memory']={'mode':'documents','project_ids':[p['id']]}
        context=conversations.resolve_question(w,db,actor,'해든은?',prev)
        monkeypatch.setattr(question_policy,'quick_answer',lambda *a,**kw:None)
        assert context['project_ids']==[other['id']] and '압연 속도' in context['query']
        assert not chat_interpreter.needs_interpreter(w,db,actor,'해든은?',context,prev)
        changed=conversations.resolve_question(w,db,actor,'아니 해든 교반 속도는 얼마야?',prev)
        assert '교반' in changed['query'] and '압연' not in changed['query']


def test_unbound_equipment_reference_asks_instead_of_guessing(client):
    from work.v3.test_questions_trash import project
    c,_=client;project(c,'해든 설비');project(c,'한솔 설비')
    thread=send(c,'이 설비 출고는 언제야?')
    result=thread['messages'][-1]['result']
    assert result['kind']=='clarification' and len(result['projects'])==2


def test_metadata_result_to_content_uses_one_project_and_new_field(client,monkeypatch):
    from work.v3.test_questions_trash import project
    from work.v3 import chat_interpreter
    c,_=client;a=project(c,'해든배터리 혼합기');project(c,'한솔 코팅라인')
    prev={'state':'done','question':'프로젝트 보여줘','context':{'query':'프로젝트 보여줘','project_ids':[a['id']],'subject':''},
          'job':{'result':{'kind':'projects','mode':'project_list','projects':[{'id':a['id'],'name':a['name']}],'result_project_ids':[a['id']]}}}
    with w.connect() as db:
        actor=w.read(db,'person','team1')
        monkeypatch.setattr(question_policy,'quick_answer',lambda *a,**kw:None)
        for q in ('거기 납품일은?','그쪽 재질도 알려줘','교육은?'):
            context=conversations.resolve_question(w,db,actor,q,prev)
            assert context['project_ids']==[a['id']],context
            assert not chat_interpreter.needs_interpreter(w,db,actor,q,context,prev)
        prev['job']['result']['projects'].append({'id':'inaccessible','name':'이전 결과'})
        context=conversations.resolve_question(w,db,actor,'거기 납품일은?',prev)
        assert context.get('clarify'), 'Multiple results must not silently pick one'


def test_private_history_and_delete_only_chat_records(client, monkeypatch):
    c, _ = client
    p, _, _ = setup_chat(c, monkeypatch)
    first = send(c, '현재 압연 속도는 얼마야?', p['id'])
    with w.connect() as db:
        before = [(row['kind'], row['id'], row['payload']) for row in db.execute("SELECT * FROM records WHERE kind NOT IN ('ai_conversation','ai_message') ORDER BY kind,id")]
    c.post('/api/demo-login', json={'username': 'team2'})
    assert c.get('/api/conversations/'+first['id']).status_code == 404
    assert c.delete('/api/conversations/'+first['id']).status_code == 404
    assert not any(x['id'] == first['id'] for x in c.get('/api/conversations').json()['items'])
    c.post('/api/demo-login', json={'username': 'team1'})
    assert c.delete('/api/conversations/'+first['id']).status_code == 200
    assert c.get('/api/conversations/'+first['id']).status_code == 404
    with w.connect() as db:
        after = [(row['kind'], row['id'], row['payload']) for row in db.execute("SELECT * FROM records WHERE kind NOT IN ('ai_conversation','ai_message') ORDER BY kind,id")]
        assert not any(m['conversation_id'] == first['id'] for m in w.all_records(db, 'ai_message'))
    assert after == before


def test_source_retains_exact_revision_and_checks_access(client, monkeypatch):
    c, _ = client
    p, meeting_record, _ = setup_chat(c, monkeypatch)
    first = send(c, '현재 압연 속도는 얼마야?', p['id'])
    message = first['messages'][0]
    url='/api/conversations/'+first['id']+'/messages/'+message['id']+'/sources/S1'
    with questions.LOCK:
        questions.JOBS.clear()
    proof = c.get(url)
    assert proof.status_code == 200, proof.text
    assert proof.json()['highlight']
    assert any('135 m/min' in row['text'] for row in proof.json()['lines'])
    with w.connect() as db:
        m=w.read(db,'meeting',meeting_record['id'])
        m['revision']+=1
        m['revisions'].append({**m['revisions'][-1],'number':m['revision'],'body':'새 본문으로 변경됨'})
        w.save(db,'meeting',m)
    assert c.get(url).json()['revision'] == 1, 'Prior answers keep their original source revision'
    c.post('/api/demo-login', json={'username':'team2'})
    assert c.get(url).status_code == 404
    c.post('/api/demo-login', json={'username':'team1'})
    with w.connect() as db:
        record=w.read(db,'project',p['id']);record['members']=[];w.save(db,'project',record)
    assert c.get(url).status_code == 403
    assert 'result' not in c.get('/api/conversations/'+first['id']).json()['messages'][0]


def test_pending_delete_blocked_and_restart_recovers_failure(client, monkeypatch):
    c, _ = client
    p, _, _ = setup_chat(c, monkeypatch)
    monkeypatch.setattr(question_policy,'quick_answer',lambda *args:None)
    monkeypatch.setattr(conversations,'watch',lambda *args:None)
    class Queue:
        def submit(self,*args):pass
    monkeypatch.setattr(questions,'POOL',Queue())
    first=send(c,'압연 속도 변경 경위는?',p['id'])
    assert first['messages'][0]['state']=='queued'
    assert c.delete('/api/conversations/'+first['id']).status_code==409
    with questions.LOCK:questions.JOBS.clear()
    recovered=c.get('/api/conversations/'+first['id']).json()
    assert recovered['messages'][0]['state']=='failed'
    assert '재시작' in recovered['messages'][0]['error']
    assert c.delete('/api/conversations/'+first['id']).status_code==200


def test_unknown_followup_requests_clarification(client, monkeypatch):
    c,_=client
    p,_,captured=setup_chat(c,monkeypatch)
    first=send(c,'프로젝트 찾아줘',p['id'])
    count=len(captured)
    second=send(c,'그건 왜 바뀐 거야?',cid=first['id'])
    assert len(captured)==count
    assert second['messages'][-1]['result']['kind']=='clarification'
    assert '어떤 항목' in second['messages'][-1]['result']['message']


def test_rename_persists_without_reordering_or_changing_messages(client, monkeypatch):
    c,_=client;p,_,_=setup_chat(c,monkeypatch)
    first=send(c,'현재 압연 속도는 얼마야?',p['id'])
    other=send(c,'현재 압연 속도는 얼마야?',p['id'])
    before_order=[t['id'] for t in c.get('/api/conversations').json()['items']]
    with w.connect() as db:
        before_rows=[tuple(row) for row in db.execute("SELECT kind,id,payload FROM records WHERE kind!='ai_conversation' ORDER BY kind,id")]
        activity=w.read(db,'ai_conversation',first['id'])['activity']
    response=c.patch('/api/conversations/'+first['id'],json={'title':'  롤프레스   속도 확인  '})
    assert response.status_code==200 and response.json()['title']=='롤프레스 속도 확인'
    restored=c.get('/api/conversations/'+first['id']).json()
    assert restored['title']=='롤프레스 속도 확인' and restored['messages']==first['messages']
    assert restored['updated_at']==first['updated_at']
    assert [t['id'] for t in c.get('/api/conversations').json()['items']]==before_order
    with w.connect() as db:
        assert w.read(db,'ai_conversation',first['id'])['activity']==activity
        assert [tuple(row) for row in db.execute("SELECT kind,id,payload FROM records WHERE kind!='ai_conversation' ORDER BY kind,id")]==before_rows
    followed=send(c,'왜 바뀐 거야?',cid=first['id'])
    assert followed['title']=='롤프레스 속도 확인' and len(followed['messages'])==2
    assert c.get('/api/conversations/'+other['id']).json()['title']==other['title']


def test_rename_ownership_and_empty_or_long_title(client, monkeypatch):
    c,_=client;p,_,_=setup_chat(c,monkeypatch)
    first=send(c,'현재 압연 속도는 얼마야?',p['id']);url='/api/conversations/'+first['id']
    for value in ('','   ','가'*61):
        assert c.patch(url,json={'title':value}).status_code==422
    assert c.patch(url,json={'title':'허용 이름','user_id':'team2'}).status_code==422
    c.post('/api/demo-login',json={'username':'team2'})
    assert c.patch(url,json={'title':'다른 사람의 대화 변경'}).status_code==404
    c.post('/api/demo-login',json={'username':'team1'})
    assert c.get(url).json()['title']==first['title']
    assert c.patch(url,json={'title':'가'*60}).status_code==200
