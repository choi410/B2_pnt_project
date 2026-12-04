import React from "react";
import { Clock } from "lucide-react";

// v10.2 목표 4: 회의일로부터 오래 지났는데 뒤 회의에 같은 대상 기록이 없는 요청·보류를 모아 보여 준다.
export function StaleChanges({ api, projectId, openMeeting }) {
  const [days, setDays] = React.useState(14);
  const [state, setState] = React.useState({ items: [], loaded: false, error: "" });
  React.useEffect(() => {
    let alive = true;
    setState(old => ({ ...old, loaded: false, error: "" }));
    const q = new URLSearchParams({ days: String(days), ...(projectId ? { project_id: projectId } : {}) });
    api("/v3/stale-changes?" + q.toString())
      .then(r => alive && setState({ items: r.items, loaded: true, error: "" }))
      .catch(err => alive && setState({ items: [], loaded: true, error: err.message }));
    return () => { alive = false; };
  }, [api, projectId, days]);
  return <section className="stale-changes" aria-label="오래 열린 요청">
    <div className="stale-head">
      <p className="muted">{"요청·보류로 남은 뒤 같은 대상이 다음 회의에 다시 나오지 않은 항목입니다. 회의일 기준."}</p>
      <label>{"기준 "}
        <select value={days} onChange={e => setDays(Number(e.target.value))}>
          {[7, 14, 30, 60].map(d => <option key={d} value={d}>{d + "일 이상"}</option>)}
        </select>
      </label>
    </div>
    {state.error && <p className="error">{state.error}</p>}
    {!state.loaded ? <p className="muted">{"불러오는 중…"}</p>
      : !state.items.length ? <p className="muted">{"오래 열린 요청이 없습니다."}</p>
      : <ul className="stale-list">
        {state.items.map(row => <li key={row.id}>
          <button type="button" onClick={() => openMeeting(row.meeting_id)}>
            <Clock size={16} aria-hidden="true" />
            <strong>{row.title}</strong>
            <span className="stale-value">{row.after}</span>
            <span className="stale-state" data-state={row.business_state}>{row.business_state}</span>
            <span className="stale-days">{row.days_open + "일째"}</span>
            <span className="muted">{(projectId ? "" : row.project_name + " · ") + row.meeting_title + " · " + (row.meeting_date || "")}</span>
          </button>
        </li>)}
      </ul>}
  </section>;
}

// v10.2 목표 3: 조용히 틀릴 수 있는 경우를 회의록 위에 '확인 필요'로 보여 준다.
export function MeetingChecks({ checks, onLines }) {
  if (!checks || !checks.length) return null;
  return <div className="meeting-checks" role="note" aria-label="확인 필요">
    <strong>{"확인 필요"}</strong>
    <ul>
      {checks.map(c => <li key={c.code}>
        <span>{c.text}</span>
        {c.lines && c.lines.length > 0 && onLines &&
          <button type="button" className="link" onClick={() => onLines(c.lines)}>{"해당 줄 보기"}</button>}
      </li>)}
    </ul>
  </div>;
}
