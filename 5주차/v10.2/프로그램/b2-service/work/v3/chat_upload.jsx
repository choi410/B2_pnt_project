import React from 'react';
import {FileText,LoaderCircle,X,CircleCheck,CircleAlert,ArrowUpRight} from 'lucide-react';
import {api,Button} from './app';

// 채팅창에 회의록 파일을 넣으면 등록까지 이어 주는 카드.
// 서버는 기존 등록 흐름을 그대로 쓴다: /v3/imports(읽기·프로젝트 추정) → /v3/register(등록·분석 시작).
export const MINUTES_ACCEPT='.xls,.xlsx,.docx,.pdf,.txt,.md';
const NEW_PROJECT='__new__';
// 기존 업로드 화면과 같은 규칙: 문서에 적힌 프로젝트명과 70% 이상 비슷한 기존 프로젝트(최대 3개)
const norm=t=>String(t||'').toLowerCase().replace(/[^0-9a-z\uAC00-\uD7A3]/g,'');
function bigrams(t){const m=new Map();for(let i=0;i<t.length-1;i++){const g=t.slice(i,i+2);m.set(g,(m.get(g)||0)+1)}return m}
function similarity(a,b){a=norm(a);b=norm(b);if(!a||!b)return 0;if(a===b)return 1;const A=bigrams(a),B=bigrams(b);let n=0;A.forEach((v,g)=>{n+=Math.min(v,B.get(g)||0)});return 2*n/(Math.max(a.length-1,1)+Math.max(b.length-1,1))}
export function nearProjects(D,name){return (D?.projects||[]).map(p=>({p,s:similarity(p.name,name)})).filter(x=>x.s>=0.7).sort((a,b)=>b.s-a.s).slice(0,3).map(x=>x.p)}
const unmatched=x=>x.declared_project&&!x.project_id;

const day=s=>s?String(s).slice(0,10).replaceAll('-','.'):'날짜 미정';
const STATE={queued:'분석 대기',running:'분석 중',ready:'분석 완료',failed:'분석 실패'};
export const analysing=m=>['queued','running'].includes(m?.analysis_state);

export function minutesFiles(list){
 return Array.from(list||[]).filter(f=>MINUTES_ACCEPT.split(',').some(ext=>f.name.toLowerCase().endsWith(ext)));
}

// 파일을 읽어 확인 카드에 쓸 항목으로 만든다.
// 서버는 한 번에 20개까지 받는다.
const chunks=(list,n=20)=>Array.from({length:Math.ceil(list.length/n)},(_,i)=>list.slice(i*n,i*n+n));
const nth=x=>{const m=/(\d+)\s*차/.exec(x.filename||'')||/(\d+)\s*차/.exec(x.title||'');return m?Number(m[1]):Infinity};
const meetingOrder=(a,b)=>(a.date||'9999').localeCompare(b.date||'9999')||nth(a)-nth(b)||String(a.filename).localeCompare(String(b.filename),'ko',{numeric:true});
export async function readMinutes(files,context='',D=null){
 const items=[],errors=[];
 for(const part of chunks(files)){
  const form=new FormData();
  part.forEach(f=>form.append('files',f));
  if(context)form.append('context',context);
  const r=await api('/v3/imports','POST',form);
  items.push(...r.items.map(item=>({...item,selected:item.project_id||item.suggested||(unmatched(item)&&D?.can_create_project&&!nearProjects(D,item.declared_project).length?NEW_PROJECT:''),title:item.title||'',date:(item.meeting_date||'').slice(0,10)})));
  errors.push(...(r.errors||[]));
 }
 // 회의 순서대로: 회의일 → 차수(파일명·회의명의 "N차") → 파일명. 서버는 받은 순서대로 분석하고,
 // 분석 때 같은 프로젝트의 앞선 회의 기록을 '이전 값'으로 쓰므로 순서가 결과에 영향을 준다.
 items.sort(meetingOrder);
 return {items,errors};
}

function projectName(D,id){return D.projects.find(p=>p.id===id)?.name||''}

export function MinutesUploadCard({batch,D,busy,onChange,onRegister,onDismiss,onOpenProject,onOpenMeeting,pendingOf=()=>0}){
 const {stage,items=[],errors=[],registered=[],error}=batch;
 const setItem=(id,patch)=>onChange({...batch,items:items.map(x=>x.id===id?{...x,...patch}:x)});
 const ready=items.length>0&&items.every(x=>x.selected&&x.title.trim());
 return <section className="chat-upload-card" aria-label="회의록 등록">
  <div className="chat-upload-head"><FileText size={18} aria-hidden="true"/><strong>회의록 등록</strong>
   {stage!=='reading'&&stage!=='saving'&&<button className="icon-button" aria-label="회의록 등록 닫기" onClick={onDismiss}><X size={16}/></button>}</div>
  {stage==='reading'&&<p className="chat-loading" role="status"><LoaderCircle className="spin" size={16}/>회의록 {batch.count}건을 읽는 중…</p>}
  {stage==='saving'&&<p className="chat-loading" role="status"><LoaderCircle className="spin" size={16}/>등록하는 중…</p>}
  {error&&<p className="chat-form-error" role="alert">{error}</p>}
  {errors.length>0&&<ul className="chat-upload-errors">{errors.map(e=><li key={e.filename||e.id}><CircleAlert size={14}/>{e.filename?`${e.filename}: `:''}{e.error}</li>)}</ul>}
  {stage==='review'&&items.length>0&&<>
   <p className="chat-upload-note">회의록에서 읽은 내용이에요. 프로젝트를 확인하고 등록하세요. 등록 후 AI 분석이 끝나면 회의록마다 검수를 거쳐 변경이력에 반영됩니다.</p>
   {[...new Set(items.filter(x=>unmatched(x)&&!x.selected).map(x=>x.declared_project))].map(name=>{const near=nearProjects(D,name),k=items.filter(x=>x.declared_project===name&&!x.selected).length,apply=v=>onChange({...batch,items:items.map(x=>x.declared_project===name&&!x.selected?{...x,selected:v}:x)});
    return <div className="chat-upload-near" key={name}>
     {near.length?<><b>유사한 이름의 프로젝트가 있습니다</b><div><em>문서</em><span>{name}</span></div>
      {near.map(p=><div key={p.id}><em>기존</em><span>{p.name}</span><button type="button" onClick={()=>apply(p.id)}>이 프로젝트로 등록</button></div>)}</>:null}
     {D.can_create_project&&<button type="button" className="chat-upload-new" onClick={()=>apply(NEW_PROJECT)}>새 프로젝트로 만들기: <b>{name}</b>{k>1?` · 같은 프로젝트명 ${k}개 파일에 함께 적용`:''}</button>}
    </div>})}
   {items.length>1&&<label className="chat-upload-bulk">전체 프로젝트<select value={items.every(x=>x.selected===items[0].selected)?items[0].selected:''} onChange={e=>{const v=e.target.value;if(v)onChange({...batch,items:items.map(x=>v===NEW_PROJECT&&!unmatched(x)?x:{...x,selected:v})})}}>
    <option value="">{items.every(x=>x.selected===items[0].selected)?'선택하세요':'파일마다 다름'}</option>
    {D.projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
    {D.can_create_project&&[...new Set(items.filter(unmatched).map(x=>x.declared_project))].length===1&&<option value={NEW_PROJECT}>새 프로젝트: {items.find(unmatched).declared_project}</option>}
   </select></label>}
   <ul className="chat-upload-rows">{items.map(x=><li key={x.id}>
    <small className="muted">{x.filename}</small>
    <label>회의명<input value={x.title} maxLength={240} onChange={e=>setItem(x.id,{title:e.target.value})}/></label>
    <div className="chat-upload-pair">
     <label>회의일<input type="date" value={x.date} onChange={e=>setItem(x.id,{date:e.target.value})}/></label>
     <label>프로젝트<select value={x.selected} onChange={e=>setItem(x.id,{selected:e.target.value})}>
      <option value="">선택하세요</option>
      {D.projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
      {unmatched(x)&&D.can_create_project&&<option value={NEW_PROJECT}>새 프로젝트: {x.declared_project}</option>}
     </select></label>
    </div>
    {x.declared_project&&<small className="muted">문서 표기: {x.declared_project}{x.reason?' · '+x.reason:''}</small>}
   </li>)}</ul>
   <div className="chat-upload-actions"><Button onClick={onDismiss} disabled={busy}>취소</Button><Button primary disabled={busy||!ready} onClick={onRegister}>{items.length}건 등록</Button></div>
  </>}
  {stage==='done'&&(()=>{
   const rows=registered.map(r=>{const m=(D.meetings||[]).find(x=>x.id===r.id);return {r,m,pid:m?.project_id||r.project_id,running:!m||analysing(m),pend:m?pendingOf(m.id):0}});
   const running=rows.filter(x=>x.running).length,pend=rows.filter(x=>!x.running&&x.pend>0),total=pend.reduce((a,x)=>a+x.pend,0);
   return <>
    <p className="chat-upload-note">{running?`AI 분석 중 ${running}건 · 끝나는 대로 검수할 항목이 표시됩니다.`:pend.length?`검수 필요 ${total}건 (회의록 ${pend.length}개) · 검수를 마쳐야 변경이력에 반영됩니다.`:'분석과 검수가 모두 끝났습니다.'}</p>
    <ul className="chat-upload-rows done">{rows.map(({r,m,pid,running,pend})=><li key={r.id}><span>{running?<LoaderCircle className="spin" size={14}/>:pend?<CircleAlert size={14}/>:<CircleCheck size={14}/>}<b>{m?.title||r.title}</b></span>
     <small>{day(m?.date||r.date)} · {projectName(D,pid)} · {r.duplicate?'이미 등록된 회의록':running?(STATE[m?.analysis_state]||'분석 대기'):m?.analysis_state==='failed'?STATE.failed||'분석 실패':pend?`검수 필요 ${pend}건`:'검수 완료'}</small>
     <span className="chat-upload-links">
      {!running&&pend>0&&onOpenMeeting&&<button className="chat-upload-open" onClick={()=>onOpenMeeting(r.id)}>검수하기<ArrowUpRight size={13}/></button>}
      {pid&&<button className="chat-upload-open" onClick={()=>onOpenProject(pid)}>변경이력 보기<ArrowUpRight size={13}/></button>}
     </span>
    </li>)}</ul>
   </>})()}
 </section>;
}

// 등록: '새 프로젝트'를 고른 항목은 문서에 적힌 이름으로 프로젝트를 먼저 만든다(같은 이름은 한 번만).
export async function registerMinutes(D,batch){
 const created={};
 for(const x of batch.items){
  if(x.selected!==NEW_PROJECT||created[x.declared_project])continue;
  const p=await api('/projects','POST',{name:x.declared_project,members:D.people.map(y=>y.id)});
  created[x.declared_project]=p.id;
 }
 const items=batch.items.map(x=>({...x,selected:x.selected===NEW_PROJECT?created[x.declared_project]:x.selected})).sort(meetingOrder);
 const byImport=Object.fromEntries(items.map(x=>[x.id,x])),registered=[],errors=[];
 for(const part of chunks(items)){
  const r=await api('/v3/register','POST',{items:part.map(x=>({id:x.id,project_id:x.selected,title:x.title.trim(),date:x.date||'',confirmed:true}))});
  // 결과는 오류가 난 항목을 뺀 입력 순서대로 온다.
  const failed=new Set((r.errors||[]).map(e=>e.id)),ok=part.filter(x=>!failed.has(x.id));
  registered.push(...r.registered.map((g,i)=>({...g,title:ok[i]?.title,date:ok[i]?.date,project_id:ok[i]?.selected})));
  errors.push(...(r.errors||[]).map(e=>({...e,filename:byImport[e.id]?.filename||''})));
 }
 return {registered,errors};
}
