"""재등록: 바이트가 같거나, 머리 칸만 다르고 본문이 같으면 새 회의록을 만들지 않는다."""
from work.v3.test_history_edit import client, w
from work.v3.test_questions_trash import project


def register(c, p, text):
    item = c.post('/api/v3/imports', files=[('files', ('회의.txt', text.encode(), 'text/plain'))]).json()['items'][0]
    r = c.post('/api/v3/register', json={'items': [{'id': item['id'], 'project_id': p['id'], 'date': '2026-11-01'}]})
    assert r.status_code == 202, r.text
    return r.json()['registered'][0]


def test_resaved_file_with_same_body_is_duplicate_but_changed_body_is_not(client):
    c, _ = client
    p = project(c, '재등록 ' + w.uid()[:6])
    head = '회의명: 협의\n회의일: 2026-11-01\n프로젝트: {}\n작성 {}\n'
    body = '1. 권취 장력\n[고객사] 권취 장력 20 N에서 22 N으로 올려 주세요.'
    first = register(c, p, head.format(p['name'], '가상 담당자') + body)
    assert not first.get('duplicate')
    assert register(c, p, head.format(p['name'], '가상 담당자') + body)['duplicate']
    assert register(c, p, head.format(p['name'], '가상 담당자(재저장)') + body)['duplicate']
    assert not register(c, p, head.format(p['name'], '가상 담당자') + body.replace('22 N', '24 N')).get('duplicate')
