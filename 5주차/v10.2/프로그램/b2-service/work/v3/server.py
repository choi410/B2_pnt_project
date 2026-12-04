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
legacy.COOKIE='b2_v10_presentation_session'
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
app.version='10.0.0'

@app.get('/api/package-info')
def package_info():
    return {'version':app.version,'service_root':str(Path(__file__).resolve().parents[2])}
def warm_engine_client():
    """With a llama.cpp engine, load the tokenizer and JSON-constraint tables once at startup so the
    first question does not pay ~10s for it. Only tokenizer files are read; no weights are loaded."""
    import logging,sys,time
    log=logging.getLogger('uvicorn.error')
    try:
        import workspace_ai as shared
        folder=Path(__file__).resolve().parents[3]/'b2-model'
        if str(folder) not in sys.path:sys.path.insert(0,str(folder))
        started=time.perf_counter()
        import runtime
        if not runtime.ENGINE_URL:return
        if shared._model is None:shared._tokenizer,shared._model=runtime.load_base()
        if not hasattr(shared,'_question_token_data'):
            from lmformatenforcer.integrations.transformers import build_token_enforcer_tokenizer_data
            shared._question_token_data=build_token_enforcer_tokenizer_data(shared._tokenizer)
        runtime.encode_prompt(shared._tokenizer,[{'role':'user','content':'준비'}])
        log.info('b2_warmup engine client ready in %.1fs',time.perf_counter()-started)
    except Exception as exc:  # engine off at startup: the first question loads it as before
        log.warning('b2_warmup skipped: %s',str(exc)[:200])

original_lifespan=app.router.lifespan_context
@asynccontextmanager
async def lifespan(app):
    async with original_lifespan(app):
        if os.environ.get('B2_ENGINE_URL') and os.environ.get('B2_WARMUP','1')=='1':
            import threading
            threading.Thread(target=warm_engine_client,name='b2-warmup',daemon=True).start()
        initialize_examples(legacy)
        with legacy.connect() as c:
            for m in legacy.all_records(c,'meeting'):
                if m.get('v3_job') and not m.get('deleted_at') and (m.get('registered_revision')!=m['revision'] or not any(r['number']==m['revision'] for r in m.get('revisions',[]))):
                    register_revision(m);legacy.save(c,'meeting',m)
        # 재시작 때 끊긴 분석(대기·진행 중)을 이어서 돌린다. 앞선 회의 기록을 '이전 값'으로 쓰므로 프로젝트·회의일·차수 순으로 넣는다.
        import re
        from work.v3.service import run_analysis
        with legacy.connect() as c:
            # 기존 시작 단계(v17)가 끊긴 분석을 먼저 '서버 재시작으로 분석이 중단' 실패로 바꿔 두므로 그것도 다시 넣는다.
            interrupted=lambda m:m.get('analysis_state') in ('queued','running') or (m.get('analysis_state')=='failed' and str(m.get('error') or '').startswith('서버 재시작으로 분석이 중단'))
            stuck=[m for m in legacy.all_records(c,'meeting') if not m.get('deleted_at') and m.get('v3_job') and interrupted(m)]
            for m in stuck:
                m.update(analysis_state='queued',analysis_phase='queued',error='');legacy.save(c,'meeting',m)
        nth=lambda m:int(n.group(1)) if (n:=re.search(r'(\d+)\s*차',m.get('filename') or m.get('title') or '')) else 10**6
        for m in sorted(stuck,key=lambda m:(m['project_id'],m.get('date') or '9999',nth(m))):
            legacy.POOL.submit(run_analysis,legacy,m['id'],m['v3_job'])
        yield
app.router.lifespan_context=lifespan

@app.get('/')
def index():
    return FileResponse(Path(__file__).with_name('workspace.html'), media_type='text/html')

@app.get('/previous')
def previous():
    return FileResponse(legacy.ROOT/'work'/'v17'/'workspace.html', media_type='text/html')
