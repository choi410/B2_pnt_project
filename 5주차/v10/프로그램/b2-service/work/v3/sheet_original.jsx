import React from 'react';
import {LoaderCircle} from 'lucide-react';
import {api} from './app';

// '원본' 탭: 엑셀 회의록 원본을 엑셀처럼 그린다(병합 셀·테두리·열 너비·굵기·정렬).
// 서버 /v3/meetings/{id}/sheet 가 셀 격자를 준다. 엑셀처럼 글은 옆 칸이 비었을 때만 넘쳐 보이고, 옆 칸에 글이 있으면 잘린다. 엑셀이 아닌 원본은 읽어 온 원문 텍스트를 보여 준다.
// 글이 넘쳐 보일 수 있는 폭: 자기 칸 + 뒤따르는 빈 칸들. 글이 있는 칸을 만나면 거기서 잘린다(엑셀과 같음).
function reach(sheet,cells,k){
 const w=c=>sheet.widths.slice(c.c,c.c+(c.cs||1)).reduce((a,b)=>a+b,0);
 let total=w(cells[k])-8;
 for(let i=k+1;i<cells.length&&!cells[i].v;i++)total+=w(cells[i]);
 return Math.max(0,total);
}

// 검수 탭: 분석 문장(meeting.lines)을 엑셀 행에 맞춘다. 발언자·(담당 · 일정 · 비고)를 뗀 본문이 그 행 글에 들어 있으면 같은 문장.
// 문장과 행은 같은 순서라 앞에서부터 차례로 맞춘다(같은 문장이 두 번 나와도 순서대로).
const flat=t=>String(t||'').replace(/\s+/g,'');
const body=t=>String(t||'').replace(/^\s*\[[^\]]+\]\s*/,'').replace(/\s*\((?:담당|일정|비고) [^()]*\)\s*$/,'');
function lineRows(sheet,lines){
 const rows=sheet.rows.map(r=>flat(r.cells.map(c=>c.v).join(' ')));
 const map={};let at=0;
 for(const line of lines||[]){
  const key=flat(body(line.text));
  if(key.length<4)continue;
  for(let i=at;i<rows.length;i++){if(rows[i].includes(key)){map[line.id]=i;at=i+1;break}}
 }
 return map;
}

export function SheetOriginal({meeting,focus=[],review=false}){
 const [state,setState]=React.useState({loading:true});
 React.useEffect(()=>{let live=true;setState({loading:true});
  api('/v3/meetings/'+meeting.id+'/sheet').then(r=>{if(live)setState({loading:false,...r})}).catch(e=>{if(live)setState({loading:false,error:e.message})});
  return()=>{live=false}},[meeting.id,meeting.revision]);
 const scroller=React.useRef(null);
 React.useEffect(()=>{if(!state.sheet||!focus.length||!scroller.current)return;
  const row=scroller.current.querySelector('tr.xl-hl');if(row)row.scrollIntoView({block:'center',behavior:'smooth'})},[state.sheet,focus.join(',')]);
 if(state.loading)return <p className="chat-loading" role="status"><LoaderCircle className="spin" size={16}/>원본을 불러오는 중…</p>;
 const sheet=state.sheet;
 if(!sheet)return <article className="paper source-lines">
  <p className="muted">{state.error||'엑셀 원본이 아니어서 읽어 온 원문 텍스트를 보여 드려요. 업로드한 파일은 오른쪽 위 원본 다운로드로 받을 수 있어요.'}</p>
  {(meeting.lines||[]).map(c=><p key={c.id}>{c.text}</p>)}
 </article>;
 const width=sheet.widths.reduce((a,b)=>a+b,0);
 const map=lineRows(sheet,meeting.lines),rowLine={};
 for(const [id,i] of Object.entries(map))(rowLine[i]??=[]).push(id);
 const lit=new Set(focus.map(id=>map[id]).filter(i=>i!=null));
 return <div className="xl-wrap">
  <p className="muted xl-caption">{state.filename} · 업로드한 엑셀 원본{review?' · 항목의 원문에서 보기를 누르면 근거 행이 형광펜으로 표시돼요':meeting.revision>1?' (웹에서 수정한 본문은 검수 탭에 있어요)':''}</p>
  <div className="xl-scroll" ref={scroller}><table className="xl-sheet" style={{width}}>
   <colgroup>{sheet.widths.map((w,i)=><col key={i} style={{width:w}}/>)}</colgroup>
   <tbody>{sheet.rows.map((r,i)=><tr key={i} style={{height:r.h}} id={rowLine[i]&&focus.find(id=>map[id]===i)?'source-'+focus.find(id=>map[id]===i):undefined} className={lit.has(i)?'xl-hl':undefined}>{r.cells.map((x,k)=>
    <td key={x.c} colSpan={x.cs>1?x.cs:undefined} rowSpan={x.rs>1?x.rs:undefined}
     className={[...x.bd].map(s=>'b'+s).join(' ')+(x.wrap||x.cs>1?' wrap':'')}
     style={{textAlign:x.al||undefined,verticalAlign:x.va,fontWeight:x.b?700:undefined,background:x.bg,fontSize:x.fs?x.fs+'pt':undefined}}>
     {x.v&&!(x.wrap||x.cs>1)&&x.al!=='center'&&x.al!=='right'?<div className="xl-flow" title={x.v} style={{width:reach(sheet,r.cells,k)}}>{x.v}</div>:x.v}</td>)}</tr>)}</tbody>
  </table></div>
 </div>;
}
