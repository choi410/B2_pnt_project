import React from "react";
import { ArrowRight, Bell, ChevronDown, FileText, X } from "lucide-react";

const endpoint = "/v3/management";
const statuses = { pending: "승인 대기", approved: "승인됨", rejected: "반려됨" };
const time = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", dateStyle: "short", timeStyle: "short",
});
const timestamp = value => Number.isFinite(Date.parse(value)) ? time.format(new Date(value)) : value;
const completedNews = {
  stage: "진행 단계가 변경됐어요",
  source: "회의록 정정 요청이 승인됐어요",
  trash: "회의록이 휴지통으로 이동했어요",
  undo: "변경 항목 확인이 취소됐어요",
  exclude: "변경 항목이 제외됐어요",
};

export function useManagement(api, userId) {
  const [data, setData] = React.useState({ items: [], count: 0, requests: [], error: "", loaded: false });
  const generation = React.useRef(0);
  const refresh = React.useCallback(async () => {
    if (!userId) return;
    const current = ++generation.current;
    try {
      const [news, requests] = await Promise.all([api(endpoint + "/news"), api(endpoint + "/requests")]);
      if (current === generation.current) setData({ ...news, requests, error: "", loaded: true });
    } catch (err) {
      if (current === generation.current) setData(old => ({ ...old, error: err.message }));
    }
  }, [api, userId]);
  React.useEffect(() => {
    setData({ items: [], count: 0, requests: [], error: "", loaded: false });
    if (!userId) return;
    void refresh();
    const timer = window.setInterval(refresh, 15000);
    window.addEventListener("focus", refresh);
    return () => { generation.current++; window.clearInterval(timer); window.removeEventListener("focus", refresh); };
  }, [userId, refresh]);
  return { ...data, refresh };
}

// Splits news into requests waiting on this user and everything else, and words each row.
export function sortNews(data, userId) {
  const requests = new Map(data.requests.map(request => [request.id, request]));
  const pending = [];
  const recent = [];
  for (const row of data.items) {
    const request = requests.get(row.request_id);
    const received = request && request.requested_by !== userId && row.label.endsWith(" 요청");
    if (received) {
      if (request.status === "pending") pending.push(row);
    } else {
      recent.push(row);
    }
  }
  const unread = [...pending, ...recent].filter(row => row.unread);
  return { requests, pending, recent, unread };
}

function describeNews(row, request) {
  const title = row.title || row.project_name;
  const action = row.label.replace(/ 요청( 승인| 반려)?$/, "");
  let headline = row.label;
  let person = row.person;
  let tone = "info";
  if (request?.status === "pending") {
    headline = action + " 요청이 왔어요";
    person = person && "요청자 " + person;
    tone = "pending";
  } else if (request?.status === "approved") {
    headline = completedNews[request.action] || action + " 요청이 승인됐어요";
    person = person && "승인 " + person;
    tone = "approved";
  } else if (request?.status === "rejected") {
    headline = (request.action === "trash" ? "휴지통 이동" : action) + " 요청이 반려됐어요";
    person = person && "반려 " + person;
    tone = "rejected";
  }
  return { title, headline, person, tone };
}

const toneLabels = { pending: "확인 필요", approved: "승인", rejected: "반려" };

function NewsRow({ row, request, onClick, className = "management-news-row" }) {
  const { title, headline, person, tone } = describeNews(row, request);
  return <button type="button" className={className} data-tone={tone} data-unread={row.unread}
    aria-label={[row.unread && "읽지 않음", headline, title, person].filter(Boolean).join(", ")}
    onClick={onClick}>
    <span className="management-news-dot" data-unread={row.unread} aria-hidden="true" />
    <span className="management-news-main">
      <strong>{headline}</strong>
      <span className="management-news-context">
        <span className="management-news-title" title={title}>{title}</span>
        {person && <span className="management-news-person"> · {person}</span>}
      </span>
    </span>
    <span className="management-news-side">
      {toneLabels[tone] && <span className="management-news-tag" data-tone={tone}>{toneLabels[tone]}</span>}
      {row.at && <time dateTime={row.at}>{timestamp(row.at)}</time>}
    </span>
  </button>;
}

export function ManagementBell({ data, userId, onSelect, onHistory }) {
  const [open, setOpen] = React.useState(false);
  const [recentOnly, setRecentOnly] = React.useState(true);
  const root = React.useRef(null);
  const trigger = React.useRef(null);
  React.useEffect(() => {
    if (!open) return;
    const click = e => { if (!root.current?.contains(e.target)) setOpen(false); };
    const key = e => { if (e.key === "Escape") { setOpen(false); trigger.current?.focus(); } };
    document.addEventListener("pointerdown", click);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", click);
      document.removeEventListener("keydown", key);
    };
  }, [open]);
  const { requests, pending, recent, unread: unreadRows } = sortNews(data, userId);
  const unread = unreadRows.length;
  const renderRow = row => <NewsRow key={row.id} row={row} request={requests.get(row.request_id)}
    onClick={() => { setOpen(false); onSelect(row); }} />;
  const shownRecent = recentOnly ? recent.slice(0, 8) : recent;
  return <div ref={root} className="management-bell" data-unread={unread > 0}>
    <button ref={trigger} type="button" className="icon-button management-trigger"
      aria-label={unread ? `새 소식 ${unread}건` : "새 소식"} aria-expanded={open}
      aria-controls={open ? "management-news" : undefined} onClick={() => {
        if (!open) { setRecentOnly(true); void data.refresh(); }
        setOpen(!open);
      }}>
      <Bell size={19} aria-hidden="true" />
      {unread > 0 && <span className="management-count" aria-hidden="true">{unread > 99 ? "99+" : unread}</span>}
    </button>
    {open && <section id="management-news" className="management-popover" aria-label="새 소식 목록">
      <header>
        <h2>새 소식</h2>
        {unread > 0 && <span className="management-unread-chip">읽지 않음 {unread}</span>}
      </header>
      {data.error && <p role="alert">{data.error}</p>}
      <div className="management-news-list">
        {pending.length > 0 && <h3 className="management-news-group">확인이 필요한 요청 <span>{pending.length}</span></h3>}
        {pending.map(renderRow)}
        {pending.length > 0 && shownRecent.length > 0 && <h3 className="management-news-group">최근 소식</h3>}
        {shownRecent.map(renderRow)}
        {recentOnly && recent.length > 8 && <button type="button" className="button management-more" onClick={() => setRecentOnly(false)}>이전 소식 더 보기</button>}
        {!pending.length && !recent.length && !data.error && <p className="muted management-news-empty">새 소식이 없어요.</p>}
      </div>
      <button type="button" className="button management-history-link" onClick={() => { setOpen(false); onHistory(); }}>
        통합 기록 보기 <span aria-hidden="true">→</span>
      </button>
    </section>}
  </div>;
}

const spotlightKey = "pnt-news-spotlight:";

// Lets the next sign-in show the arrival popup again.
export function resetNewsSpotlight() {
  try {
    for (const key of Object.keys(sessionStorage)) if (key.startsWith(spotlightKey)) sessionStorage.removeItem(key);
  } catch { /* storage unavailable: popup simply shows once per page load */ }
}

// Large popup shown once per sign-in when at least one unread notification is waiting.
export function NewsSpotlight({ data, user, onSelect, onHistory }) {
  const [rows, setRows] = React.useState(null);
  const decided = React.useRef(false);
  const primary = React.useRef(null);
  const close = React.useCallback(() => setRows(null), []);
  React.useEffect(() => {
    if (decided.current || !data.loaded || !user?.id) return;
    decided.current = true;
    const key = spotlightKey + user.id;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, "1");
    } catch { /* ignore */ }
    const { pending, unread } = sortNews(data, user.id);
    if (!unread.length) return;
    const first = new Set(pending.map(row => row.id));
    setRows([...unread.filter(row => first.has(row.id)), ...unread.filter(row => !first.has(row.id))]);
  }, [data, user?.id]);
  React.useEffect(() => {
    if (!rows) return;
    primary.current?.focus({ preventScroll: true });
    const key = e => { if (e.key === "Escape") close(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [rows, close]);
  if (!rows) return null;
  const { requests } = sortNews(data, user.id);
  const waiting = rows.filter(row => requests.get(row.request_id)?.status === "pending" &&
    requests.get(row.request_id).requested_by !== user.id).length;
  const shown = rows.slice(0, 4);
  const total = rows.length;
  return <div className="overlay news-spotlight-overlay" onMouseDown={e => { if (e.target === e.currentTarget) close(); }}>
    <section role="alertdialog" aria-modal="true" aria-labelledby="news-spotlight-title"
      aria-describedby="news-spotlight-summary" className="news-spotlight">
      <button type="button" className="icon-button news-spotlight-close" aria-label="닫기" onClick={close}>
        <X size={20} aria-hidden="true" />
      </button>
      <div className="news-spotlight-hero">
        <span className="news-spotlight-burst" aria-hidden="true" />
        <span className="news-spotlight-burst late" aria-hidden="true" />
        <span className="news-spotlight-icon" aria-hidden="true">
          <Bell size={40} strokeWidth={2.1} />
          <span className="news-spotlight-count">{total > 99 ? "99+" : total}</span>
        </span>
      </div>
      <p className="news-spotlight-eyebrow">{user.name}님, 다시 오셨네요</p>
      <h2 id="news-spotlight-title">새 알림 <em>{total}건</em>이 도착했어요</h2>
      <p id="news-spotlight-summary" className="news-spotlight-summary">
        {waiting ? <>팀장 확인이 필요한 요청이 <b>{waiting}건</b> 있어요. 지금 확인해 주세요.</> :
          "자리를 비운 사이 처리된 소식을 확인해 보세요."}
      </p>
      <div className="news-spotlight-list">
        {shown.map(row => <NewsRow key={row.id} row={row} request={requests.get(row.request_id)}
          className="management-news-row news-spotlight-row"
          onClick={() => { close(); onSelect(row); }} />)}
      </div>
      {total > shown.length && <p className="news-spotlight-more">외 {total - shown.length}건은 알림함에서 볼 수 있어요.</p>}
      <footer>
        <button type="button" className="button" onClick={close}>나중에 보기</button>
        <button ref={primary} type="button" className="button primary" onClick={() => {
          close();
          if (waiting) onSelect(shown[0]);
          else onHistory();
        }}>{waiting ? "요청 바로 확인" : "통합 기록 보기"} <ArrowRight size={16} aria-hidden="true" /></button>
      </footer>
    </section>
  </div>;
}

function MeetingPreview({ api, meetingId }) {
  const id = React.useId();
  const [open, setOpen] = React.useState(false);
  const [meeting, setMeeting] = React.useState(null);
  const [error, setError] = React.useState("");
  React.useEffect(() => {
    if (!open || meeting) return;
    let active = true;
    api("/meetings/" + encodeURIComponent(meetingId))
      .then(result => { if (active) setMeeting(result); })
      .catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [api, meetingId, open, meeting]);

  return <div className="management-preview">
    <button type="button" className="button management-preview-toggle" aria-expanded={open}
      aria-controls={open ? id : undefined}
      onClick={() => { setError(""); setOpen(!open); }}>
      <FileText size={16} aria-hidden="true" />
      {open ? "회의록 접기" : "회의록 열기"}
      <ChevronDown size={14} aria-hidden="true" />
    </button>
    {open && <section id={id} className="management-preview-content" aria-label="회의록 원문">
      {error ? <p role="alert">{error}</p> : !meeting ? <p role="status">회의록을 불러오는 중이에요.</p> :
        <>
          <div className="management-preview-header">
            <strong>{meeting.revision > 1 ? "수정 본문" : "회의록 원문"}</strong>
            {meeting.date && <time dateTime={meeting.date}>{meeting.date}</time>}
          </div>
          <div className="management-preview-text" tabIndex={0} aria-label="회의록 본문">
            {meeting.source || meeting.lines?.map(line => line.text).join("\n") || "표시할 본문이 없어요."}
          </div>
        </>}
    </section>}
  </div>;
}

const historyFilters = [["", "전체"], ["request", "요청·승인"], ["edit", "수정"], ["trash", "삭제·복원"], ["mail", "메일"]];
const kindLabels = { request: "요청·승인", edit: "수정", trash: "삭제·복원", mail: "메일" };
const clock = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", timeStyle: "short" });
const dayKey = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit" });
const dayName = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric", weekday: "short" });
const validDate = value => Number.isFinite(Date.parse(value));

function dayLabel(value) {
  if (!validDate(value)) return "날짜 없음";
  const date = new Date(value);
  const key = dayKey.format(date);
  const today = dayKey.format(new Date());
  const yesterday = dayKey.format(new Date(Date.now() - 864e5));
  const name = dayName.format(date);
  return key === today ? "오늘 · " + name : key === yesterday ? "어제 · " + name :
    key.slice(0, 4) === today.slice(0, 4) ? name : key.slice(0, 4) + "년 " + name;
}

function groupByDay(items, at) {
  const groups = [];
  for (const row of items) {
    const label = dayLabel(at(row));
    if (groups.at(-1)?.label !== label) groups.push({ label, rows: [] });
    groups.at(-1).rows.push(row);
  }
  return groups;
}

function historyShape(row) {
  const events = row.events || [];
  const request = events.find(event => event.kind === "request" && event.label.endsWith(" 요청"));
  const decision = events.find(event => event.kind === "request" && / 요청 (승인|반려)$/.test(event.label));
  const applied = events.find(event => event.kind === "trash" || event.kind === "edit");
  const action = request ? request.label.replace(/ 요청$/, "") : row.label;
  const status = request && (!decision ? "승인 대기" : decision.label.endsWith(" 반려") ? "반려됨" :
    applied?.kind === "trash" ? "이동 완료" : applied ? "반영 완료" : "승인됨");
  const tone = !request ? row.kind || "edit" : !decision ? "pending" : decision.label.endsWith(" 반려") ? "rejected" : "approved";
  const kind = request ? "request" : row.kind || "edit";
  return { events, request, decision, applied, action, status, tone, kind, processed: decision || request || row };
}

function HistoryCard({ row, api, openRequest }) {
  const { events, request, decision, applied, action, status, tone, kind, processed } = historyShape(row);
  const reason = request ? request.reason : row.reason;
  const subject = row.title || row.project_name;
  const tag = status || kindLabels[kind] || "기록";
  const detail = applied?.detail || (!request && row.detail);

  return <li className="management-history-card" data-kind={kind} data-tone={tone}>
    <details>
      <summary>
        <span className="management-news-dot history-kind-dot" data-kind={kind} aria-hidden="true" />
        <span className="management-history-summary">
          <strong className="management-history-title">{subject}</strong>
          <span className="management-history-action">
            <span>{action}</span>
            {processed.person && <span className="history-person">{processed.person}</span>}
            {row.project_name !== subject && <span className="history-project">{row.project_name}</span>}
          </span>
        </span>
        <span className="management-history-side">
          <span className="management-news-tag" data-tone={tone}>{tag}</span>
          <time dateTime={processed.at} title={timestamp(processed.at)}>
            {validDate(processed.at) ? clock.format(new Date(processed.at)) : processed.at}
          </time>
        </span>
        <span className="management-history-expand" aria-hidden="true"><ChevronDown size={16} /></span>
      </summary>
      <div className="management-history-details">
        <div className="history-detail-grid">
          {row.project_name !== subject && <><span>프로젝트</span><p>{row.project_name}</p></>}
          {processed.person && <><span>{!decision && request ? "요청자" : "처리자"}</span><p>{processed.person}</p></>}
          <span>일시</span><p>{timestamp(processed.at)}</p>
          {reason && <><span>{request ? "요청 사유" : "사유"}</span><p className="history-reason">{reason}</p></>}
          {detail && <><span>내용</span><p className="history-reason">{detail}</p></>}
          {decision?.reason && decision.reason !== reason && <><span>처리 사유</span><p className="history-reason">{decision.reason}</p></>}
        </div>
        {events.length > 1 && <div className="management-history-steps">
          <strong>처리 과정</strong>
          <ol>{[...events.filter(event => event.kind === "request"), ...events.filter(event => event.kind !== "request")].map(event => {
            const step = event === request ? "request" : event === decision ?
              event.label.endsWith(" 반려") ? "rejected" : "approved" : event === applied ? "applied" : "other";
            return <li key={event.id} data-step={step}>
              <b>{step === "request" ? "요청 접수" : step === "rejected" ? "팀장 반려" : step === "approved" ? "팀장 승인" :
                step === "applied" ? event.kind === "trash" ? "휴지통으로 이동" : "변경 반영" : event.label}</b>
              <span>{[event.person, timestamp(event.at)].filter(Boolean).join(" · ")}</span>
            </li>;
          })}</ol>
        </div>}
        {(row.can_open || row.can_review) && <div className="management-history-actions">
          {row.can_open && <MeetingPreview api={api} meetingId={row.meeting_id} />}
          {row.can_review && <button type="button" className={"button" + (request && !decision ? " primary" : "")}
            onClick={() => openRequest(row.request_id)}>
            {request && !decision ? "요청 확인" : "요청 상세"}
          </button>}
        </div>}
      </div>
    </details>
  </li>;
}

export function ManagementHistory({ api, Modal, close, projects, initialProject, initialMeeting, openRequest }) {
  const [project, setProject] = React.useState(initialProject || "");
  const [meeting, setMeeting] = React.useState(initialMeeting || "");
  const [kind, setKind] = React.useState("");
  const [offset, setOffset] = React.useState(0);
  const [result, setResult] = React.useState(null);
  const [error, setError] = React.useState("");
  const [projectChoices, setProjectChoices] = React.useState(projects);
  const resultsRef = React.useRef(null);
  React.useEffect(() => {
    let active = true;
    if (resultsRef.current) resultsRef.current.scrollTop = 0;
    setResult(null);
    setError("");
    const query = new URLSearchParams({ project_id: project, meeting_id: meeting, kind, offset, group_requests: true });
    api(endpoint + "/history?" + query).then(data => { if (active) { setResult(data); setProjectChoices(data.projects); } })
      .catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [api, project, meeting, kind, offset]);
  const groups = result ? groupByDay(result.items, row => historyShape(row).processed.at) : [];
  const waiting = result ? result.items.filter(row => historyShape(row).tone === "pending").length : 0;
  return <Modal title="통합 기록" close={close} className="management-history-modal">
    <div className="history-head">
      <p className="history-intro">요청·승인, 수정, 삭제·복원, 메일 기록을 한곳에서 확인해요.</p>
      {result && <span className="history-chips">
        <span className="management-unread-chip history-count">{result.more ? (offset + 50) + "건+" : (offset + result.items.length) + "건"}</span>
        {waiting > 0 && <span className="management-news-tag" data-tone="pending">승인 대기 {waiting}</span>}
      </span>}
    </div>
    <div className="history-toolbar">
      <label className="history-project-select"><span>프로젝트</span>
        <select value={project} onChange={e => { setProject(e.target.value); setMeeting(""); setOffset(0); }}>
          <option value="">전체 프로젝트</option>
          {project && !projectChoices.some(item => item.id === project) && <option value={project}>{project}</option>}
          {projectChoices.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      <div className="history-segments" role="group" aria-label="기록 종류">
        {historyFilters.map(([key,label]) => <button type="button" key={label} aria-pressed={key === kind}
          data-kind={key || "all"} onClick={() => { setKind(key); setOffset(0); }}>
          {key && <span className="management-news-dot history-kind-dot" data-kind={key} aria-hidden="true" />}{label}
        </button>)}
      </div>
      {meeting && <button type="button" className="button history-meeting-chip" onClick={() => { setMeeting(""); setOffset(0); }}>
        이 회의록만 보는 중 <X size={14} aria-hidden="true" />
      </button>}
    </div>
    <div ref={resultsRef} className="management-history-results" role="region" aria-label="기록 목록"
      aria-busy={!error && !result} tabIndex={0}>
      {error ? <p role="alert" className="history-state">{error}</p> :
        !result ? <p role="status" className="history-state">기록을 불러오는 중이에요.</p> :
        !result.items.length ? <p className="history-state">이 범위에 기록이 없어요.</p> :
        groups.map(group => <section key={group.label} className="history-day" aria-label={group.label}>
          <h3 className="management-news-group history-day-label">{group.label} <span>{group.rows.length}</span></h3>
          <ol className="management-timeline">{group.rows.map(row =>
            <HistoryCard key={row.request_id || row.id} row={row} api={api} openRequest={openRequest} />)}</ol>
        </section>)}
      {result && (offset > 0 || result.more) && <div className="history-pager">
        <button type="button" className="button" disabled={!offset} onClick={() => setOffset(offset-50)}>← 이전</button>
        <span>{offset + 1}–{offset + result.items.length}</span>
        <button type="button" className="button" disabled={!result.more} onClick={() => setOffset(offset+50)}>다음 →</button>
      </div>}
    </div>
  </Modal>;
}

export function ManagementRequest({ api, Modal, close, row, event, userId, changed, meetingAvailable, onViewed }) {
  const [reason, setReason] = React.useState("");
  const [rejecting, setRejecting] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const rendered = React.useRef(false);
  React.useEffect(() => {
    if (event?.unread && !rendered.current) {
      rendered.current = true;
      onViewed(event.id);
    }
  }, [event, onViewed]);

  async function decide(approved) {
    setBusy(true);
    setError("");
    try {
      await api(endpoint + "/requests/" + row.id + "/decision", "POST", {
        approved, reason: approved ? "" : reason.trim(),
      });
    } catch (err) {
      setError(err.message);
      setBusy(false);
      return;
    }
    close();
    await changed(row, approved);
  }

  const awaiting = row?.status === "pending" && row.requested_by !== userId;
  const meetingId = row?.meeting_id || event?.meeting_id;
  const footer = awaiting && (rejecting ? <>
    <button type="button" className="button" disabled={busy}
      onClick={() => { setRejecting(false); setError(""); }}>돌아가기</button>
    <button type="button" className="button primary" disabled={busy || !reason.trim()}
      onClick={() => decide(false)}>반려 확정</button>
  </> : <>
    <button type="button" className="button" disabled={busy}
      onClick={() => { setRejecting(true); setError(""); }}>반려</button>
    <button type="button" className="button primary" disabled={busy}
      onClick={() => decide(true)}>승인·반영</button>
  </>);

  return <Modal title={event?.label || row?.label || "처리 요청"} close={close} footer={footer}
    className={"management-request-modal" + (row?.current ? " management-compare-modal" : "")}>
    <div className="management-request-context">
      <div className="management-row-head">
        {row && <span className={"status" + (awaiting ? " warning" : "")}>{statuses[row.status]}</span>}
        {row ? <span className="muted">요청자 {row.requester}</span> : event?.person && <span className="muted">{event.person}</span>}
      </div>
      <h3>{row?.title || event?.title}</h3>
      {event?.project_name && event.project_name !== (row?.title || event?.title) && <small className="muted">{event.project_name}</small>}
    </div>
    {row ? <>
      <dl className="management-request-fields">
        <dt>요청 사유</dt><dd>{row.reason}</dd>
        {row.action === "stage" && <><dt>단계 변경</dt><dd>{row.before || "자동 판단"} → {row.proposal.stage || "자동 판단"}</dd></>}
        {row.decision_reason && <><dt>처리 사유</dt><dd>{row.decision_reason}</dd></>}
      </dl>
      {row.action === "source" && row.current && <div className="management-source">
        <div><strong>현재 회의록</strong><p>{row.current.title} · {row.current.date}</p><pre>{row.current.source}</pre></div>
        <div><strong>정정 요청</strong><p>{row.proposal.title} · {row.proposal.date}</p><pre>{row.proposal.source}</pre></div>
      </div>}
      {row.action === "trash" && row.status === "pending" && <p className="management-request-impact">
        승인하면 회의록이 휴지통으로 이동하고, 연결된 변경 기록은 목록에서 숨겨져요.
      </p>}
    </> : <p>{event?.reason || event?.detail}</p>}
    {meetingAvailable && meetingId && !row?.current && <MeetingPreview key={meetingId} api={api} meetingId={meetingId} />}
    {awaiting && rejecting && <label className="management-rejection">반려 사유
      <textarea autoFocus rows="2" maxLength="500" required value={reason}
        onChange={e => setReason(e.target.value)} />
    </label>}
    {error && <p role="alert">{error}</p>}
  </Modal>;
}

export function ManagementAction({ Modal, close, modal, api, saved }) {
  const [reason, setReason] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  async function submit(event) {
    event.preventDefault();
    if (!reason.trim() || busy) return;
    setBusy(true); setError("");
    try {
      if (modal.execute) await modal.execute(reason.trim());
      else await api(endpoint + "/requests", "POST", { ...modal.proposal, reason: reason.trim() });
      close();
      await saved(modal.execute ? "처리했습니다." : "팀장에게 요청을 보냈습니다.");
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }
  return <Modal title={modal.title} close={close}>
    <form onSubmit={submit}>
      {modal.description && <p>{modal.description}</p>}
      <label>사유<textarea value={reason} onChange={e => setReason(e.target.value)} required maxLength="500" rows="2" /></label>
      <button type="submit" className="button primary" disabled={busy || !reason.trim()}>{modal.execute ? "반영" : "요청 보내기"}</button>
      {error && <p role="alert">{error}</p>}
    </form>
  </Modal>;
}
