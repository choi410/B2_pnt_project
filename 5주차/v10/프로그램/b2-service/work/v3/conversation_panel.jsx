import React,{useState,useEffect,useLayoutEffect,useRef} from 'react';
import {createPortal} from 'react-dom';
import {Sparkles,FileText,FolderOpen,Loader2,X,ArrowUp,ArrowUpRight,SquarePen,History,MoreHorizontal,Trash2,ChevronRight,Pencil,Search,Paperclip,Upload} from 'lucide-react';
import {MinutesUploadCard,readMinutes,registerMinutes,minutesFiles,analysing,MINUTES_ACCEPT} from './chat_upload';
import {api,Button,Modal} from './app';
import {groupedChanges,groupedMeetings,matchingProjects} from './chat_results.mjs';

const phases={queued:'질문을 확인하고 있어요…',interpreting:'앞 대화와 질문의 뜻을 살펴보고 있어요…',searching:'관련 기록을 찾고 있어요…',waiting_model:'AI가 사용 중이에요. 잠시 기다려 주세요…',answering:'근거를 확인하며 답변하고 있어요…'};
function progressLabel(message){
 const progress=message.progress;
 if(progress?.mode!=='similar_cases')return phases[message.state]||'답변 준비 중';
 const reviewed='회의록 '+progress.searched_meetings+'건 검토';
 if(progress.stage==='selecting')return reviewed+' · 유사 사례 선별 중…';
 if(progress.stage==='verifying')return reviewed+' · 원문 근거 확인 중…';
 return reviewed+' 중…';
}
const active=m=>!['done','failed'].includes(m.state);
const canSubmitQuestion=text=>text.length>=2||/^[0-9예네응]$/.test(text);   // 한 글자 답(원인 추적의 '예')도 보낸다
const day=s=>s?s.slice(0,10).replaceAll('-','.'):'날짜 미정';
const hour=s=>s?new Date(s).toLocaleTimeString('ko-KR',{hour:'2-digit',minute:'2-digit',hour12:false}):'';
function fitInput(el){if(!el)return;el.style.height='0px';const style=getComputedStyle(el);el.style.height=Math.min(parseFloat(style.maxHeight),Math.max(parseFloat(style.minHeight),el.scrollHeight))+'px'}
const historyDate=s=>{const d=new Date(s);return Number.isNaN(d.getTime())?'':d.toLocaleDateString('sv-SE',{timeZone:'Asia/Seoul'})};
function historyGroup(s){const d=historyDate(s),today=historyDate(new Date()),yesterday=historyDate(Date.now()-86400000),week=historyDate(Date.now()-6*86400000);return d===today?'오늘':d===yesterday?'어제':d>=week?'지난 7일':'이전 대화'}
const historyStamp=s=>historyDate(s)===historyDate(new Date())?hour(s):day(s);

function ResultRow({icon:Icon,title,meta,detail,disabled,onClick}){
 return <button type="button" className="chat-result-row" disabled={disabled} onClick={onClick}>
  <Icon size={17} aria-hidden="true"/>
  <span className="chat-result-body">
   <strong>{title}</strong>
   {meta&&<small>{meta}</small>}
   {detail&&<span className="chat-result-snippet">{detail}</span>}
  </span>
  <ChevronRight size={15} aria-hidden="true"/>
 </button>;
}

function ResultPages({page,pages,count,unit,label,onPage}){
 if(pages<2)return null;
 return <nav className="chat-result-pages" aria-label={label}>
  <button type="button" disabled={!page} onClick={()=>onPage(page-1)}>이전</button>
  <span role="status">{page+1} / {pages} · {count}{unit}</span>
  <button type="button" disabled={page>=pages-1} onClick={()=>onPage(page+1)}>다음</button>
 </nav>;
}

function meetingMeta(item){return [day(item.date),item.project_name].filter(Boolean).join(' · ')}

function MeetingResultRow({item,source,meta,onOpen}){
 return <ResultRow icon={FileText} title={item.title} meta={meta} detail={item.snippet} disabled={!source}
  onClick={e=>onOpen(source,e.currentTarget)}/>;
}

function MeetingSearchResults({result,onOpen}){
 const [page,setPage]=useState(0),items=result.meetings||[],size=5,pages=Math.max(1,Math.ceil(items.length/size));
 return <div className="chat-result-list">
  {result.project_counts?.length>0&&<details className="chat-result-counts"><summary>프로젝트별 검색 건수</summary><ul>{result.project_counts.map(p=><li key={p.project_id}>{p.project_name} <b>{p.count}건</b></li>)}</ul></details>}
  <ul className="chat-result-rows" aria-label="검색 회의록">{items.slice(page*size,(page+1)*size).map(item=><li key={item.source_id}>
   <MeetingResultRow item={item} meta={meetingMeta(item)} source={result.sources?.find(s=>s.id===item.source_id)} onOpen={onOpen}/>
  </li>)}</ul>
  <ResultPages page={page} pages={pages} count={items.length} unit="건" label="검색 회의록 페이지" onPage={setPage}/>
 </div>;
}

function MeetingLookupResults({result,onOpen}){
 const [page,setPage]=useState(0),size=8,groups=groupedMeetings(result),items=groups.flatMap(g=>g.items.map(item=>({item,group:g}))),pages=Math.max(1,Math.ceil(items.length/size));
 const visible=items.slice(page*size,(page+1)*size);
 return <div className="chat-result-list">
  {groups.map(group=>{
   const rows=visible.filter(row=>row.group===group);
   if(!rows.length)return null;
   return <div className="chat-result-group" key={group.key}>
    {result.group_by&&<h4>{group.label} <small>{group.items.length}건</small></h4>}
    <ul className="chat-result-rows" aria-label={result.group_by?group.label:'조회 회의록'}>{rows.map(({item})=><li key={item.source_id}>
     <MeetingResultRow item={item} source={result.sources?.find(s=>s.id===item.source_id)} onOpen={onOpen}
      meta={[result.lookup_order==='registered_at'&&'등록일 '+day(item.group_date),'회의일 '+day(item.date),result.group_by!=='project'&&item.project_name].filter(Boolean).join(' · ')}/>
    </li>)}</ul>
   </div>;
  })}
  <ResultPages page={page} pages={pages} count={items.length} unit="건" label="조회 회의록 페이지" onPage={setPage}/>
 </div>;
}

function ProjectResultList({projects,disabled,onSelect,selecting=false}){
 const [query,setQuery]=useState('');
 const [page,setPage]=useState(0);
 const matches=matchingProjects(projects,query);
 const size=6,pages=Math.max(1,Math.ceil(matches.length/size));
 const current=Math.min(page,pages-1);
 return <div className="chat-result-list">
  {projects.length>size&&<label className="chat-result-search"><Search size={16} aria-hidden="true"/>
   <input type="search" aria-label="프로젝트명 또는 코드 검색" placeholder="프로젝트명 또는 코드 검색"
    value={query} onChange={e=>{setQuery(e.target.value);setPage(0)}}/>
  </label>}
  {matches.length?<ul className="chat-result-rows" aria-label={selecting?'프로젝트 선택':'프로젝트 결과'}>
   {matches.slice(current*size,(current+1)*size).map(project=><li key={project.id}>
    <ResultRow icon={FolderOpen} title={project.name} disabled={disabled}
     meta={[project.id,!selecting&&project.pm&&'PM '+project.pm,!selecting&&project.created_at&&'생성일 '+day(project.created_at)].filter(Boolean).join(' · ')}
     onClick={()=>onSelect(project.id)}/>
   </li>)}
  </ul>:<p className="chat-answer-note" role="status">일치하는 프로젝트가 없어요.</p>}
  <ResultPages page={current} pages={pages} count={matches.length} unit="개" label="프로젝트 페이지" onPage={setPage}/>
 </div>;
}

function MeetingChoices({meetings,onSelect,disabled}){
 const [page,setPage]=useState(0),size=6,pages=Math.max(1,Math.ceil(meetings.length/size));
 return <div className="chat-result-list">
  <ul className="chat-result-rows" aria-label="회의록 선택">{meetings.slice(page*size,(page+1)*size).map(item=><li key={item.id}>
   <ResultRow icon={FileText} title={item.title} meta={meetingMeta(item)} disabled={disabled} onClick={()=>onSelect(item.id)}/>
  </li>)}</ul>
  <ResultPages page={page} pages={pages} count={meetings.length} unit="건" label="회의록 선택 페이지" onPage={setPage}/>
 </div>;
}

function SimilarCaseProgressSummary({progress}){
 if(progress?.mode!=='similar_cases'||progress.stage!=='complete')return null;
 const {searched_meetings,matched_cases,verified_locations}=progress;
 if(![searched_meetings,matched_cases,verified_locations].every(n=>Number.isInteger(n)&&n>=0))return null;
 return <p className="chat-scope-line chat-similar-summary">열람 가능한 프로젝트 · 회의록 {searched_meetings}건 검토 · 유사 사례 {matched_cases}건 · 근거 {verified_locations}곳 확인</p>;
}

function EvidenceLink({source,onOpen,label='원문 근거',pressed}){
 return <button type="button" className="chat-evidence-link" aria-pressed={pressed} title={source.title}
  aria-label={[label,source.title,source.date&&day(source.date)].filter(Boolean).join(' · ')}
  onClick={e=>onOpen(source,e.currentTarget)}>
  <FileText size={14} aria-hidden="true"/><span>{label}</span>
  {source.date&&<small>{day(source.date)}</small>}<ChevronRight size={13} aria-hidden="true"/>
 </button>;
}

function cleanAnswer(text){
 return text.replace(/(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일/g,'$1년 $2월 $3일')
  .replace(/(\d[\d,.]*\s*(?:mm\/min|m\/min|L\/min|km\/h|rpm|MPa|kPa|mm|cm|[μµ]m|kW|kg|lx|℃|°C|%|N|m))[ \t]+(으로|에서|부터|까지|보다|로|을|를|은|는|이|가|의|에|과|와|도|만)(?=$|[^가-힣])/gi,'$1$2');
}

function AnswerLead({result,onOpen,pressed}){
 const view=result.answer_lead;
 const sources=new Map((view.proofs||result.sources||[]).map(item=>[item.id,item]));
 const proof=sources.get(view.proof);
 const currentIndex=view.rows?.findIndex(row=>row.current)??-1;
 const legacyCurrent=currentIndex<0&&view.type==='agreement'&&view.text.startsWith('현재 합의는 ');
 return <section className="chat-answer-first" aria-label="결론">
  <p className="chat-answer-text chat-answer-lead">{view.text}</p>
  {proof&&<EvidenceLink source={proof} onOpen={onOpen} pressed={pressed(proof.id)}/>}
  {!!view.rows?.length&&<ol className="chat-answer-flow" aria-label="변경 흐름">
   {view.rows.map((row,index)=>{
    const source=sources.get(row.proof);
    const state=row.state==='요청'?'request':row.state==='보류'?'hold':row.state==='철회'?'withdrawn':'agreed';
    return <li key={index}>
     <details>
      <summary><time dateTime={row.date}>{day(row.date)}</time><span className={'chat-flow-state status'+(['request','hold'].includes(state)?' warning':'')} data-state={state}>{row.state}</span><span>{row.value}</span>{(index===currentIndex||legacyCurrent&&row.proof===view.proof&&row.state.includes('합의'))&&<span className="chat-flow-current">현재 합의</span>}</summary>
      <p className="chat-answer-note">{row.quote}</p>
     </details>
     {source&&<EvidenceLink source={source} onOpen={onOpen} pressed={pressed(source.id)}/>}
    </li>;
   })}
  </ol>}
 </section>;
}

function SimilarCaseResults({result,onOpen}){
 const cases=result.cases||[], records=result.related_records||[], checks=result.general_checks||[];
 if(!cases.length&&!records.length&&!checks.length)return null;
 const sources=new Map(result.sources?.map(source=>[source.id,source]));
 const linked=new Set([result.answer_lead?.proof]);
 const primary=cases[0];
 const primaryProof=primary&&sources.get(primary.outcome_source_id);
 if(primaryProof)linked.add(primaryProof.id);
 return <section className="chat-result-list" aria-label="유사 사례 및 다음 확인 사항">
  {primary&&<article className="chat-similar-card" aria-label="유사 사례">
   <header><h3>{primary.project_name}</h3><time dateTime={primary.date}>{day(primary.date)}</time></header>
   <dl>
    <dt>문제</dt><dd>{primary.problem}</dd>
    <dt>조치</dt><dd>{primary.action}</dd>
    <dt>결과</dt><dd>{primary.outcome}</dd>
   </dl>
   {primaryProof&&<EvidenceLink source={primaryProof} onOpen={onOpen}/>}
  </article>}
  {cases.length>0&&<>
  <ul className="chat-result-rows">
   {cases.map((item,index)=><li key={item.outcome_source_id}>
    <details className="chat-answer-extra">
     <summary>{index===0&&result.answer_lead?'사례 원문 모아 보기':item.project_name+' · '+item.outcome}</summary>
     {index>0&&<p className="chat-answer-note">{item.summary} ({day(item.date)})</p>}
     <div className="chat-proof-links">{item.source_ids.map(id=>{
      const source=sources.get(id);
      if(!source||linked.has(id))return null;
      linked.add(id);
      return <EvidenceLink key={id} source={source} onOpen={onOpen}/>;
     })}</div>
    </details>
   </li>)}
  </ul></>}
  {records.length>0&&<><h3 className="chat-scope-line">참고할 회의 기록</h3>
   <ul className="chat-result-rows">{records.map(item=><li key={item.source_id} className="chat-answer-group">
    <h3><FolderOpen size={15} aria-hidden="true"/>{item.project_name}</h3>
    <p className="chat-answer-text">{item.text}</p>
    {sources.has(item.source_id)&&<div className="chat-proof-links">
     <EvidenceLink source={sources.get(item.source_id)} onOpen={onOpen}/>
    </div>}
   </li>)}</ul></>}
  {checks.length>0&&<details className="chat-answer-extra">
   <summary>다음에 확인할 사항 · 일반 안내</summary>
   <ul className="chat-result-rows">{checks.map((check,index)=><li className="chat-answer-text" key={index}>{check}</li>)}</ul>
  </details>}
 </section>;
}

function ChangeHistoryResults({result,onOpen}){
 const [page,setPage]=useState(0);
 const groups=groupedChanges(result),size=6,pages=Math.max(1,Math.ceil(groups.length/size));
 const multiple=new Set(result.change_items?.map(item=>item.project_id)).size>1;
 const proofs=new Map(result.sources?.map(source=>[source.id,source]));
 if(!groups.length)return null;
 return <div className="chat-result-list chat-change-results">
  <div className="chat-change-topics">{groups.slice(page*size,(page+1)*size).map(group=><details className="chat-change-topic" key={group.key}>
   <summary className="chat-result-row">
    <History size={17} aria-hidden="true"/>
    <span className="chat-change-topic-body">
     <strong>{group.title}</strong>
     {multiple&&<small>{group.projectName}</small>}
     {group.agreementConflict?<span className="chat-change-baseline">같은 회의일에 합의값 여러 건</span>
      :group.lastAgreement?<span className="chat-change-baseline"><span>마지막 합의값</span> {group.lastAgreement.after}
       {group.lastAgreement.review_state==='검토 전'&&<small> · 검토 전</small>}</span>
      :<span className="chat-change-baseline">표시 범위에서 확인된 합의값 없음</span>}
    </span>
    <span className="chat-change-topic-end">
     <span className="chat-change-topic-status">
      {group.latest&&<span className="chat-change-state" title={day(group.latest.date)}>최근 {group.latest.state}</span>}
      <small>{group.items.length}건</small>
     </span>
     <ChevronRight className="chat-change-chevron" size={15} aria-hidden="true"/>
    </span>
   </summary>
   <ol aria-label={group.title+' 변경 흐름'}>{group.items.map(item=>{
    const proof=proofs.get(item.source_id);
    return <li key={item.id}>
     <div className="chat-change-meta"><time>{day(item.date)}</time><span className="chat-change-state">{item.state}</span>
      {item.review_state==='검토 전'&&<small>검토 전</small>}</div>
     <p className="chat-change-value">{item.before&&<><span className="chat-change-before">{item.before}</span> → </>}{item.after||'내용 미등록'}</p>
     {proof?<EvidenceLink source={proof} onOpen={onOpen}/>:<small className="muted">연결된 원문 근거 없음</small>}
    </li>;
   })}</ol>
  </details>)}</div>
  <ResultPages page={page} pages={pages} count={groups.length} unit="개 항목" label="변경 항목 페이지" onPage={setPage}/>
 </div>;
}

function sourceLineKind(text){
 const heading=text.trim().replace(/^#{1,6}\s+|^(?:\d{1,2}[.)]|[가-하][.)])\s+/,'').replace(/[:：]\s*$/,'');
 const sections=/^(?:회의록|회의\s*(?:개요|정보|안건|내용|목적)|핵심\s*요약|주요\s*(?:논의|내용|안건)|논의\s*(?:내용|사항)|결정\s*(?:사항|내용)|합의\s*사항|추가\s*(?:확인\s*사항|요청)|확인\s*사항|후속\s*조치|향후\s*(?:계획|일정)|요구\s*사항|변경\s*사항|검토\s*사항|안건|결론)$/;
 if(sections.test(heading)||/^#{1,6}\s+\S/.test(text)&&text.length<70)return 'heading';
 if(/^(?:회의명|회의\s*제목|회의일|일시|장소|프로젝트|고객사|참석자|작성자)\s*[:：]/.test(text))return 'meta';
 if(/^(?:\d{1,3}[.)]|[-•·▪○])\s+/.test(text))return 'item';
 return 'paragraph';
}
function SourceLine({line,highlight}){
 const kind=sourceLineKind(line.text),Tag=kind==='heading'?'h3':'p';
 const parts=kind==='item'?line.text.match(/^((?:\d{1,3}[.)]|[-•·▪○])\s+)([\s\S]*)$/):kind==='meta'?line.text.match(/^([^:：]+[:：]\s*)([\s\S]*)$/):null;
 return <Tag data-source-line={line.id} className={'chat-source-line source-'+kind+(highlight?' highlight':'')}>{parts?<><span className="source-prefix">{parts[1]}</span><span>{parts[2]}</span></>:line.text}</Tag>;
}

function SourceDialog({source,busy,error,onRetry,onClose,backgroundRef}){
 const body=useRef(null),closeButton=useRef(null),preview=source.preview;
 function goToEvidence(){
  const box=body.current,row=box?.querySelector('.highlight');if(!box||!row)return;
  const heading=[...box.querySelectorAll('.source-heading')].filter(el=>el.compareDocumentPosition(row)&Node.DOCUMENT_POSITION_FOLLOWING).at(-1);
  const anchor=heading&&row.offsetTop-heading.offsetTop<box.clientHeight*.45?heading:row;
  const delta=anchor.getBoundingClientRect().top-box.getBoundingClientRect().top;
  box.scrollTop=Math.max(0,box.scrollTop+delta-24);
 }
 useLayoutEffect(()=>{
  const background=backgroundRef.current?.closest('.chat-dialog'),wasInert=background?.inert;
  closeButton.current?.focus({preventScroll:true});if(background)background.inert=true;
  return()=>{if(background)background.inert=wasInert};
 },[backgroundRef]);
 useLayoutEffect(()=>{
  const box=body.current;if(!box)return;box.scrollTop=0;
  goToEvidence();
 },[preview]);
 function handleKeys(e){
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();onClose();return}
  if(e.key!=='Tab')return;
  const controls=[...e.currentTarget.querySelectorAll('button:not([disabled]),a[href],[tabindex]:not([tabindex="-1"])')],first=controls[0],last=controls.at(-1);
  if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus()}
  else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus()}
 }
 return createPortal(<div className="chat-source-overlay" onMouseDown={e=>{if(e.target===e.currentTarget){e.stopPropagation();onClose()}}}>
  <section className="chat-source-dialog" role="dialog" aria-modal="true" aria-label="원문 근거" aria-describedby="chat-source-title" onKeyDown={handleKeys}>
   <header><div><p className="chat-source-label">원문 근거</p><h2 id="chat-source-title">{preview?.title||source.title||'회의록 원문'}</h2><p className="chat-source-details">{preview?.project_name||source.project_name}{(preview?.project_name||source.project_name)&&' · '}회의일 {day(preview?.date||source.date)}{preview&&<span> · 답변 당시 원문 v{preview.revision}</span>}</p></div><button ref={closeButton} className="icon-button" aria-label="원문 근거 닫기" onClick={onClose}><X size={22}/></button></header>
   {!busy&&!error&&preview?.highlight?.length>0&&<div className="chat-source-reading-tools"><span><i aria-hidden="true"/>답변 근거 {preview.highlight.length}곳 강조</span><button onClick={goToEvidence}>근거로 이동</button></div>}
   {busy?<div className="chat-source-status" role="status"><Loader2 className="spin" size={20}/>원문을 불러오는 중…</div>:error?<div className="chat-source-status"><p role="alert">{error}</p><Button onClick={onRetry}>다시 불러오기</Button></div>:preview?<div className="chat-source-body" ref={body} tabIndex={0} role="region" aria-label="회의록 원문"><article className="chat-source-document">{preview.lines.length?preview.lines.map(line=><SourceLine key={line.id} line={line} highlight={preview.highlight?.includes(line.id)}/>):<p className="muted">표시할 원문 내용이 없습니다.</p>}</article></div>:null}
  </section>
 </div>,document.body);
}

export function QuestionPanel({D,open,close,onOpenProject,onOpenMeeting,pendingOf,onRefresh,incomingFiles,onFilesTaken}){
 const[list,setList]=useState([]),[thread,setThread]=useState(null),[draft,setDraft]=useState(''),[sending,setSending]=useState(false),[loading,setLoading]=useState(false),[error,setError]=useState('');
 const[side,setSide]=useState(null),[source,setSource]=useState(null),[sourceBusy,setSourceBusy]=useState(false),[sourceError,setSourceError]=useState(''),[menu,setMenu]=useState(''),[deleting,setDeleting]=useState(null),[deleteBusy,setDeleteBusy]=useState(false),[historyOpen,setHistoryOpen]=useState(false);
 const[uploads,setUploads]=useState([]),[dragging,setDragging]=useState(false),fileInput=useRef(null);
 const[renaming,setRenaming]=useState(null),[renameBusy,setRenameBusy]=useState(false),[renameError,setRenameError]=useState('');
 const renameInput=useRef(null),renameTrigger=useRef(null),renameSeq=useRef(0),titleOverrides=useRef(new Map());
 const turnSeq=useRef(0),sourceSeq=useRef(0),listSeq=useRef(0),input=useRef(null),chatScroll=useRef(null),sourceReturn=useRef(null),followBottom=useRef(true),currentId=useRef('');
 currentId.current=thread?.id||'';
 const pending=thread?.messages.some(active),otherPending=list.some(t=>t.pending&&t.id!==thread?.id);
 const withTitle=t=>t&&titleOverrides.current.has(t.id)?{...t,title:titleOverrides.current.get(t.id)}:t;
 async function refreshList(){const n=++listSeq.current;try{const r=await api('/conversations');if(n===listSeq.current)setList(r.items.map(withTitle))}catch(e){if(n===listSeq.current)setError(e.message)}}
 function cancelRename(restore=true){if(renameBusy)return;renameSeq.current++;setRenaming(null);setRenameError('');if(restore)requestAnimationFrame(()=>renameTrigger.current?.isConnected&&renameTrigger.current.focus({preventScroll:true}))}
 function beginRename(item,trigger){renameSeq.current++;renameTrigger.current=trigger;setMenu('');setRenaming({id:item.id,title:item.title});setRenameError('')}
 useLayoutEffect(()=>{if(renaming){renameInput.current?.focus({preventScroll:true});renameInput.current?.select()}},[renaming?.id]);
 async function saveRename(e){
  e.preventDefault();if(!renaming||renameBusy||!renaming.title.trim())return;
  const n=renameSeq.current,id=renaming.id;setRenameBusy(true);setRenameError('');
  try{const r=await api('/conversations/'+id,'PATCH',{title:renaming.title});titleOverrides.current.set(id,r.title);listSeq.current++;setList(items=>items.map(item=>item.id===id?{...item,title:r.title}:item));setThread(t=>t?.id===id?{...t,title:r.title}:t);if(n===renameSeq.current){setRenaming(null);requestAnimationFrame(()=>renameTrigger.current?.isConnected&&renameTrigger.current.focus({preventScroll:true}))}}
  catch(e){if(n===renameSeq.current)setRenameError(e.message)}finally{setRenameBusy(false)}
 }
 function clearSource(restore=false){sourceSeq.current++;setSource(null);setSourceBusy(false);setSourceError('');const previous=sourceReturn.current;sourceReturn.current=null;if(restore&&previous)requestAnimationFrame(()=>{if(chatScroll.current)chatScroll.current.scrollTop=previous.top;if(previous.element?.isConnected)previous.element.focus({preventScroll:true})})}
 function closeSource(){clearSource(true)}
 function clearSide(){setSide(null);clearSource()}
 function closeHistoryOnSmallScreen(){if(window.matchMedia('(max-width:850px)').matches)setHistoryOpen(false)}
 function startNew(){turnSeq.current++;cancelRename(false);setThread(null);currentId.current='';setDraft('');setError('');setLoading(false);setMenu('');clearSide();followBottom.current=true;input.current?.focus()}
 useLayoutEffect(()=>{
  turnSeq.current++;sourceSeq.current++;
  if(open){titleOverrides.current.clear();startNew();refreshList()}else{setUploads([]);setDragging(false);listSeq.current++;renameSeq.current++;setRenaming(null);setRenameError('');setMenu('');setDeleting(null);setHistoryOpen(false)}
 },[open]);
 useEffect(()=>()=>{turnSeq.current++;sourceSeq.current++;listSeq.current++},[]);
 useLayoutEffect(()=>{if(open)fitInput(input.current)},[open,draft,historyOpen,side]);
 useEffect(()=>{if(!open||!input.current)return;let width=-1;const observer=new ResizeObserver(entries=>{const next=entries[0].contentRect.width;if(next!==width){width=next;fitInput(input.current)}});observer.observe(input.current);return()=>observer.disconnect()},[open]);
 useEffect(()=>{
  if(!open||!pending||!thread?.id)return;
  let valid=true,busy=false;const id=thread.id,n=turnSeq.current;
  const timer=setInterval(async()=>{if(busy)return;busy=true;try{const r=await api('/conversations/'+id);if(valid&&n===turnSeq.current&&currentId.current===id){setThread(withTitle(r));setError('');if(!r.messages.some(active))refreshList()}}catch(e){if(valid&&n===turnSeq.current)setError(e.message)}finally{busy=false}},1200);
  return()=>{valid=false;clearInterval(timer)};
 },[open,thread]);
 useEffect(()=>{
  if(!open||!list.some(t=>t.pending)||pending)return;
  const timer=setInterval(refreshList,2000);return()=>clearInterval(timer);
 },[open,list,pending]);
 const tail=thread?.messages.at(-1);
 useEffect(()=>{
  const scroll=chatScroll.current;
  if(!open||source||!followBottom.current||!scroll)return;
  const lastTurn=scroll.lastElementChild;
  if(!lastTurn?.matches('.chat-turn'))return;
  const padding=parseFloat(getComputedStyle(scroll).paddingTop)||0;
  const start=scroll.scrollTop+lastTurn.getBoundingClientRect().top-scroll.getBoundingClientRect().top-padding;
  scroll.scrollTop=Math.max(0,Math.min(start,scroll.scrollHeight-scroll.clientHeight));
 },[open,thread?.id,tail?.id,tail?.state,loading]);
 useEffect(()=>{if(!menu)return;const handler=e=>{if(!e.target.closest('.chat-history-row'))setMenu('')};document.addEventListener('click',handler);return()=>document.removeEventListener('click',handler)},[menu]);
 async function selectThread(id){
  if(sending)return;
  const n=++turnSeq.current;cancelRename(false);clearSide();setMenu('');setError('');setLoading(true);setDraft('');closeHistoryOnSmallScreen();followBottom.current=true;
  try{const r=await api('/conversations/'+id);if(n===turnSeq.current){setThread(withTitle(r));currentId.current=id}}
  catch(e){if(n===turnSeq.current)setError(e.message)}finally{if(n===turnSeq.current)setLoading(false)}
 }
 async function send(e,selection=null,text=null){
  e?.preventDefault();
  const question=(typeof text==='string'?text:draft).trim();
  if((!selection&&!canSubmitQuestion(question))||sending||pending||otherPending)return;
  const n=++turnSeq.current,cid=thread?.id||null;setSending(true);setError('');setMenu('');clearSide();followBottom.current=true;
  const request=selection?{choice_message_id:selection.messageId,[selection.kind+'_id']:selection.id}:{question};
  try{const r=await api('/conversations/questions','POST',{conversation_id:cid,...request});if(n===turnSeq.current){setThread(withTitle(r));currentId.current=r.id;if(!selection)setDraft('')}refreshList()}
  catch(e){if(n===turnSeq.current)setError(e.message)}finally{setSending(false)}
 }
 async function showSource(message,item,trigger){
  if(!source)sourceReturn.current={element:trigger||document.activeElement,top:chatScroll.current?.scrollTop||0};
  const n=++sourceSeq.current,cid=thread.id;setSource({...item,mid:message.id,sid:item.id});setSourceBusy(true);setSourceError('');
  try{const r=await api('/conversations/'+cid+'/messages/'+message.id+'/sources/'+item.id);if(n===sourceSeq.current)setSource({...item,mid:message.id,sid:item.id,preview:r})}
  catch(e){if(n===sourceSeq.current)setSourceError(e.message)}finally{if(n===sourceSeq.current)setSourceBusy(false)}
 }
 function showProject(id){clearSide();setSide({kind:'project',id});closeHistoryOnSmallScreen()}
 async function removeThread(){
  if(!deleting||deleteBusy)return;setDeleteBusy(true);setError('');
  try{await api('/conversations/'+deleting.id,'DELETE');if(thread?.id===deleting.id)startNew();setDeleting(null);setMenu('');await refreshList()}
  catch(e){setError(e.message);setDeleting(null)}finally{setDeleteBusy(false)}
 }
 // 채팅창에 회의록 파일을 넣으면 읽어서 확인 카드를 띄우고, 확인하면 등록·분석을 시작한다(v9 2026-12-02에서 옮김).
 async function addMinutes(list){
  const files=minutesFiles(list);
  if(!files.length){setError('회의록 파일(.xls, .xlsx, .docx, .pdf, .txt)만 올릴 수 있습니다.');return}
  const key=Date.now()+':'+Math.random();setError('');followBottom.current=true;
  setUploads(u=>[...u,{key,stage:'reading',count:files.length}]);
  try{const r=await readMinutes(files,side?.kind==='project'?side.id:'',D);setUploads(u=>u.map(b=>b.key===key?{...b,...r,registered:[],stage:r.items.length?'review':'done'}:b))}
  catch(e){setUploads(u=>u.map(b=>b.key===key?{...b,items:[],stage:'review',error:e.message}:b))}
 }
 async function registerBatch(batch){
  setUploads(u=>u.map(b=>b.key===batch.key?{...b,stage:'saving',error:''}:b));
  try{const r=await registerMinutes(D,batch);setUploads(u=>u.map(b=>b.key===batch.key?{...b,stage:'done',registered:r.registered,errors:r.errors}:b));onRefresh?.()}
  catch(e){setUploads(u=>u.map(b=>b.key===batch.key?{...b,stage:'review',error:e.message}:b))}
 }
 useEffect(()=>{const box=chatScroll.current;if(box&&followBottom.current)requestAnimationFrame(()=>{box.scrollTop=box.scrollHeight})},[uploads]);
 useEffect(()=>{if(!open||!incomingFiles?.files?.length)return;const files=incomingFiles.files;onFilesTaken?.();addMinutes(files)},[open,incomingFiles]);
 const watching=uploads.some(b=>b.stage==='done'&&(b.registered||[]).some(r=>{const m=(D.meetings||[]).find(x=>x.id===r.id);return !m||analysing(m)}));
 useEffect(()=>{if(!open||!watching||!onRefresh)return;const timer=setInterval(()=>{onRefresh()},4000);return()=>clearInterval(timer)},[open,watching]);
 if(!open)return null;
 const sourceMessage=source?thread?.messages.find(m=>m.id===source.mid):null;
 const project=side?.kind==='project'?D.projects.find(p=>p.id===side.id):null;
 const latestMeeting=project&&(D.meetings||[]).filter(m=>m.project_id===project.id).sort((a,b)=>(b.date||'').localeCompare(a.date||'')||(b.created_at||'').localeCompare(a.created_at||''))[0];

 return <Modal wide className="chat-dialog" title="AI" close={source?closeSource:close}>
  <div className="chat-toolbar"><span className="chat-current-title" title={thread?.title||'새 대화'}>{thread?.title||'새 대화'}</span><div className="chat-toolbar-actions"><Button className="chat-history-toggle" icon={History} aria-expanded={historyOpen} aria-controls="ai-chat-history" onClick={()=>{setHistoryOpen(!historyOpen);setMenu('')}}>최근 대화</Button><Button icon={SquarePen} disabled={sending||renameBusy} onClick={startNew}>새 대화</Button></div></div>
  <div className={'chat-layout '+(side?'has-context ':'')+(historyOpen?'history-open':'')}>
   <aside id="ai-chat-history" className="chat-history" aria-label="최근 대화"><div className="chat-history-heading"><h3>최근 대화 <span className="chat-history-count" aria-label={list.length+'개 대화'}>{list.length}</span></h3><button className="icon-button chat-history-close" aria-label="대화 목록 닫기" onClick={()=>setHistoryOpen(false)}><X size={16}/></button></div>
    <div className="chat-history-scroll">{list.length?list.map((item,index)=><React.Fragment key={item.id}>
     {(index===0||historyGroup(item.updated_at)!==historyGroup(list[index-1].updated_at))&&<h4 className="chat-history-group-label">{historyGroup(item.updated_at)}</h4>}
     <div className={'chat-history-row '+(thread?.id===item.id?'selected ':'')+(renaming?.id===item.id?'editing':'')} onKeyDown={e=>{if(e.key==='Escape'&&menu===item.id){e.preventDefault();e.stopPropagation();setMenu('');e.currentTarget.querySelector('.chat-more')?.focus()}}}>
     {renaming?.id===item.id?<form className="chat-rename-form" onSubmit={saveRename} onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();cancelRename()}if(e.key==='Enter'&&e.nativeEvent.isComposing)e.preventDefault()}}>
      <label htmlFor="chat-rename-title">대화 이름</label><input ref={renameInput} id="chat-rename-title" maxLength={60} value={renaming.title} disabled={renameBusy} aria-invalid={!!renameError} aria-describedby={renameError?'chat-rename-error':undefined} onChange={e=>{setRenaming({...renaming,title:e.target.value});setRenameError('')}}/>
      {renameError&&<p id="chat-rename-error" role="alert">{renameError}</p>}<div className="chat-rename-actions"><small>{renaming.title.length}/60</small><button type="button" disabled={renameBusy} onClick={()=>cancelRename()}>취소</button><button type="submit" disabled={renameBusy||!renaming.title.trim()}>{renameBusy?<Loader2 className="spin" size={14}/>:null}{renameBusy?'저장 중':'저장'}</button></div>
     </form>:<button className="chat-history-select" disabled={sending||renameBusy} title={item.title} aria-pressed={thread?.id===item.id} onClick={()=>selectThread(item.id)}><span>{item.title}</span><small>{item.pending?<><Loader2 className="spin" size={11}/>답변 중</>:historyStamp(item.updated_at)}</small></button>}
     <button className="icon-button chat-more" aria-label={item.title+' 대화 메뉴'} aria-expanded={menu===item.id} disabled={renameBusy||renaming?.id===item.id} onClick={()=>setMenu(menu===item.id?'':item.id)}><MoreHorizontal size={17}/></button>
     {menu===item.id&&<div className="chat-row-menu"><button disabled={item.pending||sending||renameBusy} title={item.pending?'답변 생성이 끝난 뒤 수정할 수 있습니다.':''} onClick={e=>beginRename(item,e.currentTarget.closest('.chat-history-row').querySelector('.chat-more'))}><Pencil size={14}/>이름 수정</button><button className="chat-delete-action" disabled={item.pending||sending||renameBusy} title={item.pending?'답변 생성이 끝난 뒤 삭제할 수 있습니다.':''} onClick={()=>{setDeleting(item);setMenu('')}}><Trash2 size={14}/>삭제</button></div>}
    </div></React.Fragment>):<div className="chat-history-empty"><Sparkles size={22}/><p>아직 저장된 대화가 없습니다.</p><small>질문을 보내면 여기에 모입니다.</small></div>}</div>
   </aside>
   <section className={'chat-center'+(dragging?' dragging':'')} aria-label="대화"
    onDragOver={e=>{if(Array.from(e.dataTransfer?.types||[]).includes('Files')){e.preventDefault();setDragging(true)}}}
    onDragLeave={e=>{if(!e.currentTarget.contains(e.relatedTarget))setDragging(false)}}
    onDrop={e=>{if(!e.dataTransfer?.files?.length)return;e.preventDefault();setDragging(false);addMinutes(e.dataTransfer.files)}}>
    {dragging&&<div className="chat-drop-hint" aria-hidden="true"><Upload size={26}/><p>여기에 놓으면 회의록 등록을 준비해요</p></div>}
    <div className="chat-messages" ref={chatScroll} onScroll={e=>{const b=e.currentTarget;followBottom.current=b.scrollHeight-b.scrollTop-b.clientHeight<90}}>
     {loading?<p className="chat-loading" role="status"><Loader2 className="spin" size={18}/>대화를 불러오는 중…</p>:thread?.messages.length?thread.messages.map(message=>{
      const result=message.result,groups=Object.values((result?.points||[]).reduce((out,p)=>{const id=p.project_id||'all';(out[id]??={id,name:p.project_name||D.projects.find(x=>x.id===id)?.name||'',points:[]}).points.push(p);return out},{}));
      const selection=message.selection;
      const choicesDisabled=sending||pending||otherPending;
      const onOpen=(item,button)=>showSource(message,item,button);
      const lead=result?.answer_lead;
      return <article className="chat-turn" key={message.id} aria-label={selection?'선택과 답변':'질문과 답변'}>
       {selection?<div className="chat-user-row"><p className="chat-selection">{selection.kind==='project'?<FolderOpen size={14}/>:<FileText size={14}/>}<span>{selection.kind==='project'?'프로젝트 선택':'회의록 선택'} · {selection.label}</span></p></div>:<div className="chat-user-row"><p className="chat-user-message">{message.question}</p></div>}
       <div className="chat-assistant"><div className="chat-speaker"><Sparkles size={15}/><b>PNT AI</b><time title={message.completed_at||message.created_at}>{hour(message.completed_at||message.created_at)}</time></div>
       {active(message)?<p className="chat-loading" role="status"><Loader2 className="spin" size={17}/>{progressLabel(message)}</p>:message.state==='failed'?<div className="chat-answer-error"><p role="alert">{message.error||'답변을 완료하지 못했습니다.'}</p>{selection?<button onClick={()=>send(null,{kind:selection.kind,id:selection.id,messageId:selection.message_id})}>선택 다시 적용</button>:<button onClick={()=>{setDraft(message.question);input.current?.focus()}}>질문 다시 입력</button>}</div>:<>
        {lead&&<AnswerLead result={result} onOpen={onOpen} pressed={id=>source?.mid===message.id&&source?.sid===id}/>}
        {!lead&&message.context_label&&result?.mode!=='social'&&!result?.points?.some(p=>p.project_name===message.context_label)&&!(result?.kind==='projects'&&/^\d+개 프로젝트$/.test(message.context_label))&&<p className="chat-scope-line" title={message.context_label}>{message.context_label}</p>}
        {result?.comparison_public&&<p className="chat-scope-line"><b>등록 회의록</b></p>}
        {!lead&&result?.message&&<p className="chat-answer-text">{result.answerable?cleanAnswer(result.message):result.message}</p>}
        {result?.mode==='cause_trace'&&result.options?.length>0&&message.id===thread?.messages.at(-1)?.id&&<div className="chat-quick-replies" role="group" aria-label="빠른 답">
         {result.options.map(o=><button key={o} type="button" disabled={choicesDisabled} onClick={()=>send(null,null,o)}>{o}</button>)}</div>}
        {result?.mode==='record_value_presentation'&&!groups.length&&result.sources?.length>0&&
         <div className="chat-proof-links">{result.sources.map(item=><EvidenceLink key={item.id} source={item}
          onOpen={onOpen} label="원문 근거" pressed={source?.mid===message.id&&source?.sid===item.id}/>)}</div>}
        {result?.public_sources?.length>0&&<div className="chat-proof-links" aria-label="공개 출처">{result.public_sources.map(s=><a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer"><FileText size={14}/>{s.title}</a>)}</div>}
        {result?.mode==='meeting_search'&&<MeetingSearchResults result={result} onOpen={onOpen}/>}
        {result?.mode==='meeting_lookup'&&result.meetings&&<MeetingLookupResults result={result} onOpen={onOpen}/>}
        {result?.mode==='change_history'&&<ChangeHistoryResults result={result} onOpen={onOpen}/>}
        {(result?.mode==='similar_cases'||result?.mode==='cause_trace')&&<SimilarCaseResults result={result} onOpen={onOpen}/>}
        {(lead||result?.mode==='similar_cases'||result?.mode==='change_history'||result?.mode==='meeting_lookup'&&result.meetings?[]:groups).map(group=><section className="chat-answer-group" key={group.id}>
         {group.name&&<h3><FolderOpen size={15} aria-hidden="true"/>{group.name}</h3>}
         {group.points.map((point,index)=><div className="chat-point" key={index}>
          <p className="chat-answer-text">{cleanAnswer(point.text)}</p>
          {point.sources?.length>0&&<div className="chat-proof-links">{point.sources.map(id=>{
           const item=result.sources?.find(s=>s.id===id);
           return item&&<EvidenceLink key={id} source={item} onOpen={onOpen}
            label={result.mode==='meeting_lookup'?'회의록 보기':'원문 근거'} pressed={source?.mid===message.id&&source?.sid===id}/>;
          })}</div>}
         </div>)}
        </section>)}
        {result?.mode==='similar_cases'&&<SimilarCaseProgressSummary progress={message.progress}/>}
        {result?.comparison_public&&<section className="chat-answer-group" aria-label="공개 자료">
         <p className="chat-scope-line"><b>공개 자료</b></p><p className="chat-answer-text">{result.comparison_public.message}</p>
         {result.comparison_public.sources.length>0&&<div className="chat-proof-links">{result.comparison_public.sources.map(s=>
          <a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer"><FileText size={14}/>{s.title}</a>)}</div>}
        </section>}
        {result?.kind==='projects'&&result.projects?.length>0&&<ProjectResultList projects={result.projects} onSelect={showProject}/>}
        {result?.kind==='clarification'&&result.projects?.length>0&&<ProjectResultList projects={result.projects} selecting disabled={choicesDisabled}
         onSelect={id=>send(null,{kind:'project',id,messageId:message.id})}/>}
        {result?.kind==='clarification'&&result.meetings?.length>0&&<MeetingChoices meetings={result.meetings} disabled={choicesDisabled}
         onSelect={id=>send(null,{kind:'meeting',id,messageId:message.id})}/>}
        {result?.notice&&<details className="chat-result-notes"><summary>조회 기준 보기</summary><p className="chat-answer-note">{result.notice}</p></details>}
        {result?.omitted_projects?.length>0&&<p className="chat-answer-note">답변에 포함되지 않은 프로젝트: {result.omitted_projects.map(p=>p.name).join(', ')}</p>}
       </>}
      </div></article>;
     }):uploads.length?null:<div className="chat-welcome"><Sparkles size={28}/><h3>무엇이 궁금하세요?</h3><p>프로젝트 일정, 회의록, 유사 사례를 물어보세요. 회의록 파일을 끌어다 놓으면 등록할 수 있어요.</p><div className="chat-examples">{['도담셀 롤프레스 2호기에서 압연 속도를 올렸더니 롤 온도가 기준을 넘어. 어떻게 하면 좋지?','새 코터 프로젝트에서 고객이 코팅 폭을 넓혀 달라는데 가장자리 편차가 걱정돼. 예전에 어떻게 했어?','아직 결론이 안 난 요청만 보여줘'].map(q=><button key={q} disabled={sending} onClick={()=>{setDraft(q);input.current?.focus()}}>{q}</button>)}</div></div>}
     {uploads.map(b=><MinutesUploadCard key={b.key} batch={b} D={D} busy={b.stage==='saving'} onChange={next=>setUploads(u=>u.map(x=>x.key===b.key?next:x))} onRegister={()=>registerBatch(b)} onDismiss={()=>setUploads(u=>u.filter(x=>x.key!==b.key))} onOpenProject={onOpenProject} onOpenMeeting={onOpenMeeting} pendingOf={pendingOf}/>)}
    </div>
    <div className="chat-compose-area">{error&&<p className="chat-form-error" role="alert">{error}</p>}{otherPending&&<p className="chat-compose-note">다른 대화의 답변이 끝나면 질문을 보낼 수 있습니다.</p>}<form className="chat-composer" onSubmit={send}><button type="button" className="chat-attach" aria-label="회의록 파일 첨부" title="회의록 파일 첨부 (.xls, .xlsx, .docx, .pdf, .txt)" disabled={sending} onClick={()=>fileInput.current?.click()}><Paperclip size={18}/></button><input ref={fileInput} type="file" multiple hidden accept={MINUTES_ACCEPT} onChange={e=>{const files=Array.from(e.target.files||[]);e.target.value='';if(files.length)addMinutes(files)}}/><textarea ref={input} autoFocus rows={1} maxLength={500} disabled={sending||pending} aria-label="질문 입력" placeholder={thread?'이어서 물어보세요':'궁금한 내용을 입력하세요'} value={draft} onChange={e=>setDraft(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();send(e)}}}/><button type="submit" className="chat-send" aria-label="질문 보내기" disabled={sending||pending||otherPending||!canSubmitQuestion(draft.trim())}>{sending||pending?<Loader2 className="spin" size={19}/>:<ArrowUp size={20}/>}</button></form><p className="chat-compose-note">Enter로 전송 · Shift+Enter로 줄바꿈 · 📎 또는 끌어다 놓기로 회의록 등록</p></div>
   </section>
   {side&&<aside className="chat-context" aria-label="프로젝트 정보"><div className="chat-context-heading"><h3>프로젝트 정보</h3><button className="icon-button" aria-label="프로젝트 정보 닫기" onClick={clearSide}><X size={18}/></button></div>
    {project?<div className="chat-context-scroll"><small className="muted">{project.id}</small><h2 className="chat-project-title">{project.name}</h2><dl className="chat-project-info"><dt>프로젝트 PM</dt><dd>{D.people.find(p=>p.id===project.pm)?.name||'미정'}</dd><dt>최근 회의</dt><dd>{latestMeeting?<>{day(latestMeeting.date)}<p>{latestMeeting.title}</p></>:'등록된 회의록이 없습니다.'}</dd></dl><Button primary icon={ArrowUpRight} onClick={()=>onOpenProject(project.id)}>변경이력 보기</Button></div>:<p>현재 접근할 수 없는 프로젝트입니다.</p>}
   </aside>}
  </div>
  {source&&<SourceDialog source={source} busy={sourceBusy} error={sourceError} onRetry={()=>showSource(sourceMessage,source)} onClose={closeSource} backgroundRef={chatScroll}/>}
  {deleting&&<div className="chat-delete-overlay"><section className="chat-delete-confirm" role="alertdialog" aria-modal="true" aria-labelledby="chat-delete-heading"><h3 id="chat-delete-heading">이 대화를 삭제할까요?</h3><p>{deleting.title}</p><p className="muted">질문·답변 기록이 삭제됩니다. 회의록과 프로젝트 자료는 유지됩니다.</p><div className="actions"><Button disabled={deleteBusy} onClick={()=>setDeleting(null)}>취소</Button><Button primary disabled={deleteBusy} icon={Trash2} onClick={removeThread}>대화 삭제</Button></div></section></div>}
 </Modal>;
}
