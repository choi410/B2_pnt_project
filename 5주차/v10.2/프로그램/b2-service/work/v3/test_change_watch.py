"""변경이력 지켜보기: 합의 충돌 경고, 오래 열린 요청 모아 보기·알림."""
from datetime import date
from work.v3.test_history_edit import client, w
from work.v3.test_questions_trash import project, meeting
from work.v17.changes import make_proposals
from work.v3 import change_watch


def add(m, title, after, state, before=''):
    e = make_proposals(w, m, [{'title': title, 'category': '사양', 'before': before, 'after': after,
                               'business_state': state, 'evidence': [m['lines'][-1]['id']]}], [])[0]
    with w.connect() as db:
        w.save(db, 'change_event', e)
    return e


def confirm(c, e):
    r = c.post(f"/api/v3/changes/{e['id']}/review", json={'action': '확인', 'version': e['version']})
    assert r.status_code == 200, r.text
    return r.json()


def news(c):
    return c.get('/api/v3/management/news').json()['items']


def test_new_agreement_that_silently_overrides_earlier_one_warns(client):
    c, _ = client
    p = project(c, '충돌 ' + w.uid()[:6])
    m1 = meeting(c, p, '선압은 3.0 ton/cm로 합의했다.', '2026-10-01')
    m2 = meeting(c, p, '선압은 3.5 ton/cm로 한다.', '2026-11-01')
    confirm(c, add(m1, '선압', '3.0 ton/cm', '확정'))
    second = confirm(c, add(m2, '선압', '3.5 ton/cm', '확정'))
    assert second['agreement_conflict']['kind'] == 'overrides' and second['agreement_conflict']['value'] == '3.0 ton/cm'
    c.post('/api/demo-login', json={'username': 'team2'})
    assert any(n['label'] == '합의 충돌 확인' and '3.0 ton/cm' in n['detail'] for n in news(c))


def test_change_that_names_the_earlier_value_is_not_a_conflict(client):
    c, _ = client
    p = project(c, '변경 ' + w.uid()[:6])
    m1 = meeting(c, p, '선압은 3.0 ton/cm로 합의했다.', '2026-10-01')
    m2 = meeting(c, p, '선압을 3.0에서 3.5 ton/cm로 바꾸기로 했다.', '2026-11-01')
    confirm(c, add(m1, '선압', '3.0 ton/cm', '확정'))
    second = confirm(c, add(m2, '선압', '3.5 ton/cm', '확정', before='3.0 ton/cm'))
    assert second['agreement_conflict'] is None
    same = confirm(c, add(m2, '선압', '3.6 ton/cm', '확정', before='3.0 ton/cm'))
    assert same['agreement_conflict']['kind'] == 'same_meeting'


def test_stale_requests_are_listed_and_notified_once(client):
    c, _ = client
    p = project(c, '요청 ' + w.uid()[:6])
    old = meeting(c, p, '권취 장력 22 N 요청했다.', '2026-10-01')
    answered = meeting(c, p, '절단 폭 155 요청했다.', '2026-10-01')
    later = meeting(c, p, '절단 폭 155로 확정.', '2026-10-20')
    recent = meeting(c, p, '코팅 폭 800 요청.', date.today().isoformat())
    e = add(old, '권취 장력', '22 N', '요청')
    add(answered, '절단 폭', '155', '요청')
    add(later, '절단 폭', '155', '확정')
    add(recent, '코팅 폭', '800', '요청')
    rows = c.get('/api/v3/stale-changes', params={'project_id': p['id']}).json()['items']
    assert [r['title'] for r in rows] == ['권취 장력'] and rows[0]['days_open'] >= 14
    with w.connect() as db:
        db.execute("DELETE FROM records WHERE kind='change_watch_sweep'")
    first = [n for n in news(c) if n['detail'].startswith('권취 장력')]
    assert len(first) == 1 and first[0]['label'].endswith('일째 요청')
    with w.connect() as db:
        db.execute("DELETE FROM records WHERE kind='change_watch_sweep'")
    assert len([n for n in news(c) if n['detail'].startswith('권취 장력')]) == 1
