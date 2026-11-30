"""처음 합류한 사람용 브리핑: 백그라운드 갱신 + 즉시 열리는 화면(/onboarding).

- 백그라운드 작업 스레드가 프로젝트마다 '등록·분석이 끝난 회의'의 지문(fingerprint)을 보고, 바뀌었으면 상태를 다시 만든다.
  판정은 단계별로 SQLite에 캐시되어 있어서, 새 회의 하나가 들어오면 그 회의 몫만 모델을 부른다.
- 브리핑 API는 저장된 상태를 읽어 기준 회의 시점의 모습만 계산한다(모델 호출 없음, 즉시 응답).
"""
from pathlib import Path
import hashlib
import json
import os
import threading
import time
import traceback

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from work.v3 import onboarding, onboarding_model

STATE = 'onboarding_state'
PROGRESS = 'onboarding_progress'
INTERVAL = 15  # 초. 새로 분석이 끝난 회의를 확인하는 주기


class Cache:
    """판정 단위 캐시. 같은 입력이면 모델을 다시 부르지 않는다."""
    def __init__(self, w):
        self.w = w
        with w.connect() as c:
            c.execute('CREATE TABLE IF NOT EXISTS onboarding_cache(key TEXT PRIMARY KEY,value TEXT NOT NULL,created_at TEXT NOT NULL)')

    def get(self, key):
        with self.w.connect() as c:
            row = c.execute('SELECT value FROM onboarding_cache WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def set(self, key, value):
        with self.w.connect() as c:
            c.execute('INSERT OR REPLACE INTO onboarding_cache VALUES(?,?,?)', (key, json.dumps(value, ensure_ascii=False), self.w.now()))


def lines_hash(m):
    return hashlib.sha256(json.dumps(m.get('lines') or [], ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()[:16]


def project_inputs(w, c, project_id):
    """기록(DB)에서 이 프로젝트의 회의와 변경 기록. ready: 등록·분석이 끝난 회의, pending: 아직 분석 중인 회의."""
    meetings = sorted([m for m in w.all_records(c, 'meeting') if m['project_id'] == project_id and not m.get('deleted_at') and m.get('lines')],
                      key=onboarding.order_key)
    ready = [m for m in meetings if (m.get('analysis_state') or 'ready') == 'ready']
    pending = [m for m in meetings if m not in ready]
    by = {m['id']: m for m in ready}
    changes = []
    for e in w.all_records(c, 'change_event'):
        m = by.get(e.get('meeting_id'))
        if not m or e.get('review_state') == '제외' or e.get('superseded_by_revision') or e.get('source_revision') != m.get('revision'):
            continue
        refs = {x['id']: x['text'] for x in m['lines']}
        changes.append({**e, 'quotes': [refs[x] for x in e.get('evidence') or [] if x in refs], 'meeting_date': m.get('date', '')})
    changes.sort(key=lambda e: (e.get('effective_date') or e['meeting_date'], e.get('created_at') or ''))
    return ready, pending, changes


def fingerprint(ready, changes, model):
    return onboarding.digest('state', model, [(m['id'], m.get('revision'), m.get('date'), lines_hash(m)) for m in ready],
                             [(e['id'], e.get('title'), e.get('before'), e.get('after'), e.get('business_state'), e.get('evidence')) for e in changes])


class Worker:
    def __init__(self, w):
        self.w = w
        self.wake = threading.Event()
        self.first = []            # 화면에서 요청한 프로젝트를 먼저 처리
        self.lock = threading.Lock()
        self.thread = None

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self.loop, name='b2-onboarding', daemon=True)
            self.thread.start()

    def kick(self, project_id):
        with self.lock:
            if project_id not in self.first:
                self.first.append(project_id)
        self.wake.set()

    def loop(self):
        time.sleep(3)
        while True:
            try:
                self.tick()
            except Exception:
                traceback.print_exc()
            self.wake.wait(INTERVAL)
            self.wake.clear()

    def progress(self, project_id, **values):
        with self.w.connect() as c:
            self.w.save(c, PROGRESS, {'id': project_id, 'updated_at': self.w.now(), **values})

    def tick(self):
        w = self.w
        with w.connect() as c:
            projects = [p for p in w.all_records(c, 'project') if not p.get('deleted_at')]
        with self.lock:
            first, self.first = self.first, []
        projects.sort(key=lambda p: (p['id'] not in first, first.index(p['id']) if p['id'] in first else 0))
        try:
            ask, profile = onboarding_model.select(w.AI_LOCK)
        except Exception as error:
            for p in projects:
                self.progress(p['id'], status='no_model', message=str(error)[:200])
            return
        for p in projects:
            self.update(p, ask, profile)

    def update(self, project, ask, profile):
        w = self.w
        with w.connect() as c:
            ready, pending, changes = project_inputs(w, c, project['id'])
            try:
                old = w.read(c, STATE, project['id'])
            except HTTPException:
                old = None
        if not ready:
            return
        mark = fingerprint(ready, changes, profile['model'])
        if old and old.get('fingerprint') == mark:
            waiting = [m['id'] for m in pending]
            with w.connect() as c:
                try:
                    now = w.read(c, PROGRESS, project['id'])
                except HTTPException:
                    now = {}
            if now.get('status') != 'ready' or now.get('pending') != waiting:
                self.progress(project['id'], status='ready', done=len(ready), total=len(ready), pending=waiting,
                              model=old.get('model'), seconds=old.get('seconds'))
            return
        started = time.perf_counter()

        def step(stage, done, total, detail):
            self.progress(project['id'], status='updating', stage=stage, done=done, total=total, detail=str(detail)[:80],
                          model=profile['model'], pending=[m['id'] for m in pending])
        try:
            state = onboarding.build_state(ready, changes, ask, profile, Cache(w), step)
        except Exception as error:
            self.progress(project['id'], status='error', message=str(error)[:200], pending=[m['id'] for m in pending])
            return
        state.update(id=project['id'], fingerprint=mark, updated_at=w.now(), seconds=round(time.perf_counter() - started, 1))
        with w.connect() as c:
            w.save(c, STATE, state)
        self.progress(project['id'], status='ready', done=len(ready), total=len(ready), model=profile['model'],
                      pending=[m['id'] for m in pending], seconds=state['seconds'])


def build_router(w):
    r = APIRouter()
    worker = Worker(w)
    if os.environ.get('B2_TEAM_TESTING') != '1' and os.environ.get('B2_ONBOARDING_WORKER', '1') == '1':
        worker.start()
    r.worker = worker

    @r.get('/onboarding')
    def page():
        return FileResponse(Path(__file__).with_name('onboarding.html'), media_type='text/html')

    @r.get('/api/onboarding/options')
    def options(actor=Depends(w.user)):
        with w.connect() as c:
            projects = [p for p in w.all_records(c, 'project') if actor['id'] in p['members'] and not p.get('deleted_at')]
            ids = {p['id'] for p in projects}
            meetings = sorted([m for m in w.all_records(c, 'meeting') if m['project_id'] in ids and not m.get('deleted_at') and m.get('lines')],
                              key=onboarding.order_key)
        return {'user': {'id': actor['id'], 'name': actor['name']},
                'projects': [{'id': p['id'], 'name': p['name'],
                              'meetings': [{'id': m['id'], 'title': m.get('title'), 'date': m.get('date'),
                                            'ready': (m.get('analysis_state') or 'ready') == 'ready'} for m in meetings if m['project_id'] == p['id']]}
                             for p in projects]}

    @r.get('/api/onboarding/briefing')
    def briefing(project_id: str, as_of: str = '', role: str = '', actor=Depends(w.user)):
        role = ' '.join(str(role).split())[:40]
        with w.connect() as c:
            project = w.project(c, project_id, actor)
            ready, pending, changes = project_inputs(w, c, project['id'])
            people = w.all_records(c, 'person')
            try:
                state = w.read(c, STATE, project['id'])
            except HTTPException:
                state = None
            try:
                progress = w.read(c, PROGRESS, project['id'])
            except HTTPException:
                progress = {'status': 'waiting'}
        worker.kick(project['id'])
        done = {m['id'] for m in (state or {}).get('meetings') or []}
        if state is None or not done:
            return {'status': progress.get('status', 'waiting'), 'progress': progress, 'briefing': None}
        if as_of and as_of not in done:
            as_of = ''  # 아직 반영되지 않은 회의를 고르면 반영된 마지막 회의 기준으로 보여 준다.
        upto = as_of or state['meetings'][-1]['id']
        cut = next(i for i, m in enumerate(ready) if m['id'] == upto) + 1 if upto in {m['id'] for m in ready} else len(ready)
        part = ready[:cut]
        ids = {m['id'] for m in part}
        view = onboarding.view(state, upto, role, project, people, part, [e for e in changes if e['meeting_id'] in ids])
        behind = [m for m in ready if m['id'] not in done]
        status = 'updating' if progress.get('status') == 'updating' or behind else 'partial' if pending else progress.get('status', 'ready')
        return {'status': status,
                'progress': progress, 'briefing': view, 'as_of_meeting_id': upto,
                'reflected': len(done), 'total': len(ready) + len(pending),
                'not_reflected': [{'title': m.get('title'), 'date': m.get('date')} for m in behind + pending],
                'updated_at': state.get('updated_at'), 'seconds': state.get('seconds')}

    return r
