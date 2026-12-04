"""검수 수정 기록(review_log/1): 검수 동작마다 한 줄, 원래 AI 값과 사람 값, 오류 유형."""
from work.v3.test_history_edit import client,setup_change,body,w
from work.v3 import review_log


def logs():
    with w.connect() as db:return sorted(w.all_records(db,'review_log'),key=lambda e:(e['at'],e.get('seq',0)))


def test_edit_then_confirm_is_logged_with_ai_and_human_values(client,monkeypatch):
    c,_=client;p,m,e,_=setup_change(c)
    monkeypatch.setenv('B2_DATA_ORIGIN','virtual')
    r=c.patch('/api/v3/changes/'+e['id'],json=body(e,after='2026-12-18',evidence=[m['lines'][0]['id']]))
    assert r.status_code==200,r.text
    edit=logs()[-1]
    assert edit['schema']=='review_log/1' and edit['action']=='수정' and edit['change_id']==e['id']
    assert edit['ai']['after']=='2026-12-23' and edit['human']['after']=='2026-12-18'
    assert 'after' in edit['changed_fields'] and '근거' in edit['error_types']
    assert any(t.startswith('새 값-') for t in edit['error_types'])
    assert edit['origin']=='virtual' and edit['holdout'] is False
    assert edit['source']['file_sha256']==(m.get('fingerprint') or '')
    assert {x['id'] for x in edit['source']['lines']}>={m['lines'][0]['id']}
    item=r.json()
    r=c.post(f"/api/v3/changes/{e['id']}/review",json={'action':'확인','version':item['version']})
    assert r.status_code==200,r.text
    last=logs()[-1]
    assert last['action']=='확인' and last['ai']['after']=='2026-12-23'
    per=review_log.summarize(logs())
    assert per[m['id']]['수정']==1 and per[m['id']]['확인']==0
    assert len(list(review_log.export_training(logs())))==2


def test_exclude_logged_and_real_data_not_exported(client,monkeypatch):
    c,_=client;p,m,e,_=setup_change(c)
    monkeypatch.delenv('B2_DATA_ORIGIN',raising=False)
    r=c.post(f"/api/v3/changes/{e['id']}/review",json={'action':'제외','version':e['version']})
    assert r.status_code==200,r.text
    last=logs()[-1]
    assert last['action']=='제외' and last['error_types']==['헛짚음'] and last['human'] is None
    assert last['origin']=='real'
    assert not list(review_log.export_training(logs()))


def test_holdout_files_are_marked(client,monkeypatch,tmp_path):
    c,_=client;p,m,e,_=setup_change(c)
    with w.connect() as db:
        mm=w.read(db,'meeting',m['id']);mm['fingerprint']='a'*64;w.save(db,'meeting',mm)
    (tmp_path/'holdout.txt').write_text('A'*64)
    monkeypatch.setenv('B2_HOLDOUT_HASHES',str(tmp_path/'holdout.txt'));monkeypatch.setenv('B2_DATA_ORIGIN','virtual')
    monkeypatch.setattr(review_log,'_HOLDOUT',None)
    c.post(f"/api/v3/changes/{e['id']}/review",json={'action':'제외','version':e['version']})
    assert logs()[-1]['holdout'] is True
    assert not list(review_log.export_training(logs()))
    monkeypatch.setattr(review_log,'_HOLDOUT',None)


def test_value_error_types():
    lines=[{'id':'L1','text':'전원 220V로 변경, 비고: 380V 검토'},{'id':'L2','text':'용량 500L'}]
    ai={'title':'전원','before':'','after':'220V','business_state':'요청','evidence':['L1']}
    assert review_log.classify('수정',ai,{**ai,'after':'220 V'},lines)==[]
    assert review_log.classify('수정',ai,{**ai,'after':'220볼트'},lines)==['새 값-단위']
    assert review_log.classify('수정',ai,{**ai,'after':'380V'},lines)==['새 값-비고 칸']
    assert review_log.classify('수정',ai,{**ai,'after':'500L'},lines)==['새 값-다른 행']
    assert review_log.classify('수정',ai,{**ai,'business_state':'확정'},lines)==['상태-요청→확정']
    assert review_log.classify('수정',{**ai,'after':''},{**ai,'after':'220V'},lines)==['새 값-빠짐']
