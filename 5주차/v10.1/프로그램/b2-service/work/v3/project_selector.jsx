import React from "react";
import { Check, ChevronDown, Folder, Search, X } from "lucide-react";

const normalize = value => String(value || "").normalize("NFKC").toLocaleLowerCase().replace(/[\s-]/g, "");

export function ProjectSelector({ projects, projectId, onChange, disabled, contextKey }) {
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState("");
  const root = React.useRef(null), trigger = React.useRef(null), input = React.useRef(null);
  const panelId = React.useId();
  const selected = projects.find(project => project.id === projectId);
  const matches = projects.filter(project => normalize(project.name + " " + project.id).includes(normalize(query)));
  const [recent, setRecent] = React.useState(() => { try { return JSON.parse(localStorage.getItem("pnt-v83-recent-projects") || "[]"); } catch { return []; } });
  const showRecent = !query && projects.length > 6;
  const recentRows = showRecent ? recent.map(id => projects.find(project => project.id === id)).filter(Boolean).slice(0, 3) : [];
  const restRows = matches.filter(project => !recentRows.includes(project));
  const row = project => <button type="button" key={project.id} className="global-project-option" title={project.name + " · " + project.id}
    aria-pressed={project.id === projectId} onClick={() => choose(project.id)}>
    <span>{project.name}</span><small>{project.id}</small>
    {project.id === projectId && <Check size={16} aria-hidden="true" />}
  </button>;
  const close = (focus = false) => { setOpen(false); if (focus) trigger.current?.focus(); };
  React.useEffect(() => { setOpen(false); setQuery(""); }, [projectId, contextKey, disabled]);
  React.useEffect(() => {
    if (!open) return;
    input.current?.focus();
    const outside = event => { if (!root.current?.contains(event.target)) setOpen(false); };
    const escape = event => { if (event.key === "Escape") { event.preventDefault(); setOpen(false); trigger.current?.focus(); } };
    const focusOutside = event => { if (!root.current?.contains(event.target)) setOpen(false); };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    document.addEventListener("focusin", focusOutside);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
      document.removeEventListener("focusin", focusOutside);
    };
  }, [open]);
  const choose = id => {
    if (onChange(id) === false) return;
    if (id) setRecent(list => { const next = [id, ...list.filter(x => x !== id)].slice(0, 3); try { localStorage.setItem("pnt-v83-recent-projects", JSON.stringify(next)); } catch {} return next; });
    close(true);
    setQuery("");
  };
  return <div className="global-project" ref={root}>
    <button type="button" className="global-project-trigger" ref={trigger} disabled={disabled}
      title={selected ? selected.name + " · " + selected.id : "전체 프로젝트"} aria-label={selected ? `프로젝트 선택: ${selected.name} (${selected.id})` : "프로젝트 선택: 전체 프로젝트"}
      aria-haspopup="listbox" aria-expanded={open} aria-controls={panelId}
      onClick={() => { setQuery(""); setOpen(value => !value); }}>
      <Folder size={19} aria-hidden="true" />
      <span className="global-project-code">{selected?.name || "전체 프로젝트"}</span>
      <ChevronDown size={16} aria-hidden="true" />
    </button>
    {open && <section className="global-project-panel" id={panelId} aria-label="프로젝트 선택">
      {projects.length > 6 && <label className="global-project-search"><Search size={17} aria-hidden="true" />
        <input ref={input} type="search" value={query} onChange={event => setQuery(event.target.value)}
          placeholder="이름 또는 코드 검색" aria-label="프로젝트 이름 또는 코드 검색" />
      </label>}
      <div className="global-project-options">
        <button type="button" className="global-project-option global-project-all" aria-pressed={!projectId} onClick={() => choose("")}>
          <span>전체 프로젝트</span>{!projectId && <Check size={16} aria-hidden="true" />}
        </button>
        {recentRows.length > 0 && <p className="global-project-group">최근 선택</p>}
        {recentRows.map(row)}
        {recentRows.length > 0 && restRows.length > 0 && <p className="global-project-group">전체</p>}
        {restRows.map(row)}
        {!matches.length && <p className="global-project-empty" role="status">{projects.length ? "검색 결과가 없습니다." : "등록된 프로젝트가 없습니다."}</p>}
      </div>
    </section>}
  </div>;
}
