"""Connected B2 interface; reuses existing local storage, identity and models."""
from pathlib import Path
from contextlib import asynccontextmanager
import os
from fastapi.responses import FileResponse
from work.v17 import server as legacy
from work.v3.service import build_router,register_revision
from work.v3 import question_policy
from work.v17.questions import build_router as questions_router
from work.v3.trash import build_router as trash_router
from work.v3.requirements import build_router as requirements_router
from work.v3.conversations import build_router as conversations_router
from work.v3.approval import build_router as approval_router
from work.v3.change_category import build_router as category_router
from work.v3.management import build_router as management_router
from work.v3.sample_workspace import initialize as initialize_examples

app = legacy.app
legacy.COOKIE='b2_v9_presentation_session'
def retain_routes(router):
    # FastAPI can retain included routers instead of flattening their routes.
    for route in router.routes:
        child=getattr(route,'original_router',None)
        if child is not None:retain_routes(child)
    router.routes[:] = [r for r in router.routes if getattr(r,'path','')!='/' and not getattr(r,'path','').startswith('/api/questions')]
retain_routes(app.router)
question_routes=questions_router(legacy,question_policy)
app.include_router(question_routes)
app.include_router(conversations_router(legacy,question_routes))
app.include_router(build_router(legacy))
app.include_router(trash_router(legacy))
app.include_router(requirements_router(legacy))
app.include_router(approval_router(legacy))
app.include_router(category_router(legacy))
app.include_router(management_router(legacy))
from work.v3.impact_router import build_router as impact_router
app.include_router(impact_router(legacy))
app.version='9.0.0'

@app.get('/api/package-info')
def package_info():
    return {'version':app.version,'service_root':str(Path(__file__).resolve().parents[2])}
original_lifespan=app.router.lifespan_context
@asynccontextmanager
async def lifespan(app):
    async with original_lifespan(app):
        initialize_examples(legacy)
        with legacy.connect() as c:
            for m in legacy.all_records(c,'meeting'):
                if m.get('v3_job') and not m.get('deleted_at') and (m.get('registered_revision')!=m['revision'] or not any(r['number']==m['revision'] for r in m.get('revisions',[]))):
                    register_revision(m);legacy.save(c,'meeting',m)
        yield
app.router.lifespan_context=lifespan

@app.get('/')
def index():
    return FileResponse(Path(__file__).with_name('workspace.html'), media_type='text/html')

@app.get('/previous')
def previous():
    return FileResponse(legacy.ROOT/'work'/'v17'/'workspace.html', media_type='text/html')


# ---- 회의록 MES 시뮬레이션 (simulation.html) ----
from fastapi import Depends as _SimDepends, HTTPException as _SimHTTPException, Body as _SimBody
import re as _sim_re
_SIM_TAIL=_sim_re.compile(r'\(((?:담당|일정|비고)\s[^()]*)\)\s*$')
def _sim_line(text):
    """'(담당 A · 비고 C)' 꼬리를 시뮬레이터 형식 '(A · - · C)'로 바꾼다."""
    text=str(text or '').strip()
    m=_SIM_TAIL.search(text)
    if not m:return text
    v={'담당':'-','일정':'-','비고':'-'}
    for part in m.group(1).split('·'):
        part=part.strip()
        for k in v:
            if part.startswith(k):v[k]=part[len(k):].strip() or '-'
    return text[:m.start()].rstrip()+f" ({v['담당']} · {v['일정']} · {v['비고']})"

@app.get('/simulation')
def simulation_page():
    return FileResponse(Path(__file__).with_name('simulation.html'), media_type='text/html')

@app.get('/api/sim/meetings')
def sim_meetings(project:str='',actor=_SimDepends(legacy.user)):
    if not project:return {'project':None,'meetings':[]}
    with legacy.connect() as c:
        p=legacy.project(c,project,actor)
        rows=[m for m in legacy.all_records(c,'meeting') if m.get('project_id')==project and not m.get('deleted_at')]
    rows.sort(key=lambda m:(str(m.get('date') or ''),str(m.get('created_at') or '')))
    out=[]
    for m in rows:
        lines=[l.get('text','') for l in (m.get('lines') or []) if isinstance(l,dict)]
        if not lines:lines=str(m.get('source') or '').splitlines()
        out.append({'id':m['id'],'title':m.get('title') or '','date':m.get('date') or '','text':'\n'.join(_sim_line(t) for t in lines if str(t).strip())})
    return {'project':{'id':p['id'],'name':p.get('name','')},'meetings':out}

@app.get('/api/sim/ai-status')
def sim_ai_status(actor=_SimDepends(legacy.user)):
    from work.v17 import llm as _llm
    try:return {'ok':bool(_llm.stage_available())}
    except Exception:return {'ok':False}

@app.post('/api/sim/ai')
def sim_ai(body:dict=_SimBody(...),actor=_SimDepends(legacy.user)):
    from work.v17 import llm as _llm
    prompt=str(body.get('prompt') or '')[:12000]
    if not prompt:raise _SimHTTPException(400,'요청 내용이 비었습니다.')
    if not legacy.AI_LOCK.acquire(timeout=120):raise _SimHTTPException(503,'AI가 다른 작업 중입니다.')
    try:
        text,_=_llm.stage_chat([{'role':'user','content':prompt}],1200)
    except Exception as exc:
        raise _SimHTTPException(503,'AI를 쓸 수 없습니다: '+str(exc)[:120])
    finally:
        legacy.AI_LOCK.release()
    return {'text':text}
