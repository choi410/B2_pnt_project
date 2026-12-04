"""변경이력 지켜보기 (v10.2 목표 4). 규칙 기반, AI 호출 없음.

1. 합의 충돌: 사람이 '확정' 항목을 확인할 때, 같은 대상의 이전 확정값과 다르고 이전 값 칸도 그 확정값을
   가리키지 않으면(= 이전 합의를 바꾼다는 말이 회의록에 없으면) 경고를 붙이고 프로젝트 사람들에게 알림을 보낸다.
   같은 회의록 안에서 같은 대상의 확정값이 둘로 갈려도 충돌이다. 확인 자체는 막지 않는다.
2. 오래 열린 요청: '요청'·'보류'로 남은 항목 중 같은 대상의 뒤 회의 기록이 없고 회의일로부터 N일(기본 14일)이
   지난 것을 모아 보여 준다. 알림함에는 항목마다 기간 구간(14일, 28일, ...)마다 한 번만 넣는다.
"""
import os
import re
from datetime import date

from work.v3.review_tier import _same_subject, _same_value

STALE_DAYS = int(os.environ.get('B2_STALE_DAYS') or 14)
OPEN_STATES = ('요청', '보류')


def _date(value):
    m = re.match(r'(\d{4})-(\d{1,2})-(\d{1,2})', str(value or ''))
    return date(int(m[1]), int(m[2]), int(m[3])) if m else None


def _live(e):
    return not e.get('superseded_by_revision') and e.get('review_state') != '제외'


def conflict_for(item, events, dates):
    """확인하려는 확정 항목이 이전 합의와 부딪히면 {'kind','value','meeting_id','change_id','text'}, 아니면 None."""
    if item.get('business_state') != '확정' or not item.get('after'):
        return None
    mine = dates.get(item['meeting_id'], '')
    same = [e for e in events if e['id'] != item['id'] and _live(e) and e['project_id'] == item['project_id']
            and e.get('business_state') == '확정' and e.get('review_state') == '확인됨' and _same_subject(e, item)]
    here = [e for e in same if e['meeting_id'] == item['meeting_id'] and not _same_value(e.get('after'), item['after'])]
    if here:
        e = here[0]
        return {'kind': 'same_meeting', 'value': e.get('after'), 'meeting_id': e['meeting_id'], 'change_id': e['id'],
                'text': f'같은 회의록에서 "{e.get("title")}"이(가) "{e.get("after")}"(으)로도 확정돼 있습니다.'}
    earlier = sorted((e for e in same if dates.get(e['meeting_id'], '') < mine),
                     key=lambda e: (dates.get(e['meeting_id'], ''), e.get('confirmed_at') or ''))
    if not earlier:
        return None
    last = earlier[-1]
    if _same_value(item['after'], last.get('after')) or _same_value(item.get('before'), last.get('after')):
        return None
    return {'kind': 'overrides', 'value': last.get('after'), 'meeting_id': last['meeting_id'], 'change_id': last['id'],
            'text': f'이전 회의에서 확정된 "{last.get("after")}"과(와) 다른 값을 확정합니다. 회의록에 이전 값이 적혀 있지 않습니다.'}


def check_on_confirm(w, c, item, actor):
    """확인 직후 호출. 충돌이면 item['agreement_conflict']에 남기고 알림. 실패해도 확인은 그대로."""
    try:
        from work.v3.management import record
        events = w.all_records(c, 'change_event')
        dates = {m['id']: m.get('date') or '' for m in w.all_records(c, 'meeting')}
        hit = conflict_for(item, events, dates)
        item['agreement_conflict'] = hit
        if hit:
            p = w.read(c, 'project', item['project_id'])
            m = w.read(c, 'meeting', item['meeting_id'])
            record(w, c, p, '합의 충돌 확인', actor['id'], mid=m['id'], title=m.get('title', ''),
                   detail=f'{item["title"]}: 이전 확정 {hit["value"]} → 이번 확정 {item["after"]}. {hit["text"]}',
                   kind='change_watch', recipients=[x for x in p['members'] if x != actor['id']])
        return hit
    except Exception:
        return None


def stale(events, dates, today=None, days=STALE_DAYS):
    """오래 열린 요청·보류 목록(오래된 순)."""
    today = today or date.today()
    live = [e for e in events if _live(e)]
    out = []
    for e in live:
        if e.get('business_state') not in OPEN_STATES:
            continue
        when = _date(dates.get(e['meeting_id']))
        if not when:
            continue
        age = (today - when).days
        if age < days:
            continue
        later = [x for x in live if x['id'] != e['id'] and x['project_id'] == e['project_id'] and _same_subject(x, e)
                 and (dates.get(x['meeting_id']) or '') > (dates.get(e['meeting_id']) or '')]
        if later:
            continue
        out.append({'id': e['id'], 'project_id': e['project_id'], 'meeting_id': e['meeting_id'], 'title': e.get('title'),
                    'category': e.get('category'), 'business_state': e['business_state'], 'after': e.get('after'),
                    'meeting_date': dates.get(e['meeting_id']), 'days_open': age, 'review_state': e.get('review_state')})
    return sorted(out, key=lambda x: -x['days_open'])


def sweep(w, c, today=None, days=STALE_DAYS):
    """하루 한 번, 오래 열린 요청을 알림함(관리 소식)에 넣는다. 항목·기간 구간(14일, 28일, ...)마다 한 번.
    받는 사람: 회의록 작성자와 그 항목을 확인한 사람."""
    from work.v3.management import record
    today = today or date.today()
    mark = 'stale-' + today.isoformat()
    if c.execute("SELECT 1 FROM records WHERE kind='change_watch_sweep' AND id=?", (mark,)).fetchone():
        return 0
    w.save(c, 'change_watch_sweep', {'id': mark, 'at': w.now()})
    projects = {p['id']: p for p in w.all_records(c, 'project')}
    meetings = {m['id']: m for m in w.all_records(c, 'meeting') if not m.get('deleted_at')}
    events = [e for e in w.all_records(c, 'change_event') if e['project_id'] in projects and e['meeting_id'] in meetings]
    dates = {k: m.get('date') or '' for k, m in meetings.items()}
    have = {r[0] for r in c.execute("SELECT id FROM records WHERE kind='management_event' AND id LIKE 'stale:%'")}
    made = 0
    for row in stale(events, dates, today, days):
        key = f"stale:{row['id']}:{row['days_open'] // days}"
        if key in have:
            continue
        p, m = projects[row['project_id']], meetings[row['meeting_id']]
        e = next(x for x in events if x['id'] == row['id'])
        who = [x for x in dict.fromkeys([m.get('author'), e.get('confirmed_by')]) if x and x in p['members']]
        if not who:
            continue
        record(w, c, p, f"{row['days_open']}일째 {row['business_state']}", 'system', mid=m['id'], title=m.get('title', ''),
               detail=f"{row['title']}: {row['after']} (회의일 {row['meeting_date']}, 뒤 회의에 같은 대상 기록 없음)",
               kind='change_watch', recipients=who, event_id=key)
        made += 1
    return made
