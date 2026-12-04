"""영향 분석 API: 마스터플랜 대비 일정, 품질·일정 지연 기록별 결론 카드 (impact.py가 계산, AI는 설명)."""
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from work.v3 import impact as I


class JudgeBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    cause: str = Field('', max_length=300)
    tried: str = Field('', max_length=300)
    use_ai: bool = True


class Settings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    equipment: str = ''
    buffer: int = Field(14, ge=0, le=120)


def build_router(w):
    r = APIRouter(prefix='/api/v3')
    from work.v3.change_category import active_events
    from work.v3.service import stage_of

    def load(c, pid, actor):
        p = w.project(c, pid, actor)
        events, meetings = active_events(w, c, pid)
        ms = sorted(meetings.values(), key=lambda m: (m.get('date') or '', m.get('created_at') or ''))
        for m in ms:
            m['_stage'] = stage_of(m)['stage']
        stage_now = p.get('stage_manual') or next((m['_stage'] for m in reversed(ms) if m['_stage']), None)
        plan = I.build_plan(p, events, ms, stage_now, settings=p.get('impact_settings'))
        return p, events, ms, plan

    def facts(c, p, events, plan, e, cause='', tried=''):
        prob = I.match_problem(e, plan['equipment']) if e.get('category') == '품질' else None
        sim = I.similar_history([x for x in w.all_records(c, 'change_event') if x['project_id'] != p['id']], p['id'], e)
        F = I.facts_for(e, prob, plan, cause, tried, sim)
        return prob, sim, F

    @r.get('/projects/{pid}/impact')
    def impact(pid: str, actor=Depends(w.user)):
        from work.v17 import llm
        with w.connect() as c:
            p, events, ms, plan = load(c, pid, actor)
            cards = {}
            for card in w.all_records(c, 'impact_card'):
                if card['project_id'] == pid and (card['event_id'] not in cards or card['created_at'] > cards[card['event_id']]['created_at']):
                    cards[card['event_id']] = card
            issues = []
            for it in I.issues_of(events + I.detected_quality(ms, events)):
                e = it['event']
                prob, sim, F = facts(c, p, events, plan, e)
                card = cards.get(e['id'])
                issues.append({'kind': it['kind'], 'open': it['open'], 'event': {k: e.get(k) for k in ('id', 'title', 'category', 'before', 'after', 'business_state', 'effective_date', 'quotes', 'meeting_id', 'version', 'origin')},
                               'meeting_title': next((m['title'] for m in ms if m['id'] == e['meeting_id']), ''),
                               'problem': prob and {'id': prob['문제 ID'], 'name': prob['문제'], 'standard': prob.get('기준')},
                               'verdict': I.verdict(F), 'facts': F, 'similar': sim,
                               'card': card and {**card, 'stale': card.get('event_version') != e.get('version')}})
            issues.sort(key=lambda x: ({'high': 0, 'mid': 1, 'low': 2}[x['verdict']['level']], not x['open']))
        try:
            ai_ready = bool(llm.stage_available())
        except Exception:
            ai_ready = False
        return {'project': {'id': p['id'], 'name': p['name'], 'pm': p.get('pm')}, 'plan': I.public_plan(plan), 'issues': issues,
                'equipments': I.EQUIPMENT, 'settings': p.get('impact_settings') or {}, 'ai_ready': ai_ready,
                'can_edit': actor['id'] == p.get('pm') or actor.get('level') == 'leader',
                'source_note': '표준공정표·원인조치·비용기준은 가상 자료입니다. 일정·비용 숫자는 코드가 계산하고 AI는 설명만 씁니다.'}

    @r.post('/projects/{pid}/impact/{eid}/judge')
    def judge(pid: str, eid: str, body: JudgeBody, actor=Depends(w.user)):
        from work.v17 import llm
        with w.connect() as c:
            p, events, ms, plan = load(c, pid, actor)
            e = next((x for x in events + I.detected_quality(ms, events) if x['id'] == eid), None)
            if not e:
                raise HTTPException(404, '분석할 기록을 찾지 못했습니다. 목록을 새로고침해 주세요.')
            prob, sim, F = facts(c, p, events, plan, e, body.cause.strip(), body.tried.strip())
        v = I.verdict(F); ans = None; how = '규칙 판단'; note = ''; model = ''
        if body.use_ai:
            try:
                ready = llm.stage_available()
            except Exception:
                ready = False
            if not ready:
                note = 'AI 모델이 꺼져 있어 규칙 판단을 보여 줍니다.'
            elif not w.AI_LOCK.acquire(timeout=90):
                note = 'AI가 다른 분석 중이라 규칙 판단을 보여 줍니다. 잠시 뒤 다시 판단해 주세요.'
            else:
                try:
                    text, metrics = llm.stage_chat([{'role': 'user', 'content': I.prompt(F, v)}], 900)
                    model = (metrics or {}).get('model', '')
                    cand = I.parse_answer(text)
                    bad = I.verify(cand, F)
                    if bad:
                        note = 'AI 답을 버렸습니다: ' + ', '.join(bad[:3]) + '. 규칙 판단을 보여 줍니다.'
                    else:
                        ans = cand; how = 'AI 판단 (계산 결과 검증 통과)'
                except Exception as exc:
                    note = 'AI 판단에 실패해 규칙 판단을 보여 줍니다. ' + str(exc)[:80]
                finally:
                    w.AI_LOCK.release()
        if not ans:
            ans = I.rule_answer(F)
        card = {'id': w.uid(), 'project_id': pid, 'event_id': eid, 'event_version': e.get('version'), 'created_at': w.now(),
                'actor': actor['id'], 'verdict': v, 'facts': F, 'answer': ans, 'how': how, 'note': note, 'model': model,
                'inputs': {'cause': body.cause.strip(), 'tried': body.tried.strip()}}
        with w.connect() as c:
            w.save(c, 'impact_card', card)
        return card

    @r.patch('/projects/{pid}/impact/settings')
    def settings(pid: str, body: Settings, actor=Depends(w.user)):
        if body.equipment and body.equipment not in I.EQUIPMENT:
            raise HTTPException(422, '장비를 다시 골라 주세요.')
        with w.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            p = w.project(c, pid, actor)
            if not (actor['id'] == p.get('pm') or actor.get('level') == 'leader'):
                raise HTTPException(403, 'PM이나 팀장이 바꿀 수 있습니다.')
            p['impact_settings'] = {'equipment': body.equipment, 'buffer': body.buffer}
            w.save(c, 'project', p)
        return {'ok': True}

    return r
