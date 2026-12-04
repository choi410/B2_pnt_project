// 영향 분석: 회의록 기록 → 일정(마스터플랜)·비용 영향 계산 → 결론 카드
import React from "react";
import { ArrowLeft, AlertTriangle, CheckCircle2, CircleHelp, LoaderCircle, RefreshCw, Sparkles, Factory } from "lucide-react";

const LEVEL = {
  high: { cls: "impact-level high", Icon: AlertTriangle },
  mid: { cls: "impact-level mid", Icon: CircleHelp },
  low: { cls: "impact-level low", Icon: CheckCircle2 },
};
const days = (n) => (n > 0 ? "+" + n + "일" : n < 0 ? n + "일" : "0일");
const fmtDate = (s) => (s ? s.replaceAll("-", ".") : "-");

function Verdict({ v }) {
  const L = LEVEL[v.level] || LEVEL.mid;
  return (
    <span className={L.cls}>
      <L.Icon size={15} aria-hidden="true" />
      {v.label}
    </span>
  );
}

function PlanPanel({ data, api, reload }) {
  const p = data.plan;
  const [eq, setEq] = React.useState(data.settings.equipment || "");
  const [buf, setBuf] = React.useState(data.settings.buffer ?? p.buffer);
  const [saving, setSaving] = React.useState(false);
  const late = p.slack < 0;
  async function save() {
    setSaving(true);
    try {
      await api("/v3/projects/" + data.project.id + "/impact/settings", "PATCH", { equipment: eq, buffer: Number(buf) || 0 });
      await reload();
    } finally {
      setSaving(false);
    }
  }
  return (
    <section className="impact-card impact-plan">
      <div className="section-head">
        <h2>일정 — 마스터플랜 대비</h2>
        <span className="muted">
          표준공정표 · {p.equipment}
          {p.equipment_guessed ? " (장비 이름으로 찾지 못해 가정)" : ""}
        </span>
      </div>
      <div className="impact-kpis">
        <div>
          <small>계약 기준</small>
          <b>{fmtDate(p.contract.date)}</b>
          <span className="muted">{p.contract.note}</span>
        </div>
        <div>
          <small>현재 예측</small>
          <b>{fmtDate(p.forecast.date)}</b>
          <span className="muted">{p.contract.name}</span>
        </div>
        <div>
          <small>납기 여유</small>
          <b className={late ? "bad" : p.slack < 7 ? "warn" : "ok"}>{late ? -p.slack + "일 지연" : p.slack + "일"}</b>
          <span className="muted">현재 단계 {p.stage || "판정 없음"}</span>
        </div>
      </div>
      <table className="impact-table">
        <thead>
          <tr>
            <th>마일스톤</th>
            <th>기준선</th>
            <th>현재 예측</th>
            <th className="n">차이</th>
            <th>회의록 합의</th>
            <th>결정 요인</th>
          </tr>
        </thead>
        <tbody>
          {p.milestones.map((m) => (
            <tr key={m.code}>
              <td>{m.name}</td>
              <td>{fmtDate(m.base)}</td>
              <td>{fmtDate(m.forecast)}</td>
              <td className={"n " + (m.delta > 0 ? "bad" : m.delta < 0 ? "ok" : "")}>{days(m.delta)}</td>
              <td>{m.agreed ? fmtDate(m.agreed) : <span className="muted">-</span>}</td>
              <td className="muted">{m.why}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted impact-note">
        기준점: {p.anchor.note}.
        {p.conflicts?.length > 0 &&
          " 표준 공정 기간보다 짧게 합의된 일정: " +
            p.conflicts.map((c) => `${c.title} ${fmtDate(c.agreed)} (표준 ${fmtDate(c.standard)}, ${c.days}일 압축)`).join(", ") +
            "."}
        {p.stage_check &&
          ` 마지막 회의(${fmtDate(p.stage_check.last_meeting)})가 '${p.stage_check.stage}' 단계인데 기준선상 이 단계는 ${fmtDate(
            p.stage_check.plan_end
          )}에 끝납니다 (${p.stage_check.days}일 차이). 기준점이나 장비 설정을 확인하세요.`}
      </p>
      {data.can_edit && (
        <div className="impact-settings">
          <label>
            장비 기준
            <select value={eq} onChange={(e) => setEq(e.target.value)}>
              <option value="">자동 ({p.equipment})</option>
              {data.equipments.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          <label>
            납기 여유
            <input type="number" min="0" max="120" value={buf} onChange={(e) => setBuf(e.target.value)} /> 일
          </label>
          <button className="button" disabled={saving} onClick={save}>
            {saving ? "저장 중" : "설정 저장"}
          </button>
        </div>
      )}
    </section>
  );
}

function ActionTable({ F, picked }) {
  const rows = F["조치 후보"];
  if (!rows.length) return null;
  return (
    <table className="impact-table">
      <thead>
        <tr>
          <th>조치</th>
          <th>원인 (가정)</th>
          <th>결과</th>
          <th className="n">일정</th>
          <th className="n">추가 지연</th>
          <th className="n">비용</th>
          <th>부담</th>
          <th className="n">지체상금</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((a) => (
          <tr key={a["행 ID"]} className={picked.has(a["행 ID"]) ? "picked" : a["이 원인일 때 결과"] !== "해결" ? "dim" : ""}>
            <td>
              <b>{a["행 ID"]}</b> {a["조치"]}
            </td>
            <td>{a["원인"]}</td>
            <td>{a["이 원인일 때 결과"]}</td>
            <td className="n">{a["일정 영향 (일)"]}일</td>
            <td className={"n " + (a["추가 지연 (일)"] > 0 ? "bad" : "")}>{a["추가 지연 (일)"]}일</td>
            <td className="n">{a["비용 표시"]}</td>
            <td>{a["부담 주체"]}</td>
            <td className={"n " + (a["지체상금 위험 (원)"] > 0 ? "bad" : "")}>{a["지체상금 표시"]}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function IssueCard({ it, data, api, reload }) {
  const e = it.event;
  const card = it.card;
  const [cause, setCause] = React.useState(card?.inputs?.cause || "");
  const [tried, setTried] = React.useState(card?.inputs?.tried || "");
  const [busy, setBusy] = React.useState(false);
  const [err, setErr] = React.useState("");
  const F = card?.facts || it.facts;
  const A = card?.answer;
  const picked = new Set((A?.["추천"] || []).map((r) => r["행 ID"]));
  async function run() {
    setBusy(true);
    setErr("");
    try {
      await api("/v3/projects/" + data.project.id + "/impact/" + e.id + "/judge", "POST", { cause, tried, use_ai: true });
      await reload();
    } catch (x) {
      setErr(x.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <article className="impact-card impact-issue">
      <header>
        <div>
          <span className="impact-kind">{it.kind === "품질" ? "품질·이슈" : "일정 지연"}{e.origin ? " · " + e.origin : ""}</span>
          <h3>{e.title}</h3>
          <p className="impact-values">
            {e.before && <span>{e.before}</span>}
            {e.before && " → "}
            <b>{e.after}</b>
            <span className="status">{e.business_state === "확정" ? "합의" : e.business_state}</span>
          </p>
        </div>
        <Verdict v={card?.verdict || it.verdict} />
      </header>
      <p className="impact-why">{(card?.verdict || it.verdict).why}</p>
      {A ? (
        <div className="impact-answer">
          {A["요약"] && <p className="impact-summary">{A["요약"]}</p>}
          <dl>
            <dt>원인 판단</dt>
            <dd>{A["원인 판단"]}</dd>
            {A["추천"]?.length > 0 && (
              <>
                <dt>추천 조치</dt>
                <dd>
                  <ol>
                    {A["추천"].map((r) => {
                      const a = F["조치 후보"].find((x) => x["행 ID"] === r["행 ID"]);
                      return (
                        <li key={r["행 ID"]}>
                          <b>{a ? a["조치"] : r["행 ID"]}</b>
                          {a && (
                            <span className="muted">
                              {" "}
                              · 일정 {a["일정 영향 (일)"]}일 · 비용 {a["비용 표시"]} · 추가 지연 {a["추가 지연 (일)"]}일
                            </span>
                          )}
                          <p>{r["이유"]}</p>
                        </li>
                      );
                    })}
                  </ol>
                </dd>
              </>
            )}
            {A["결정 필요"]?.length > 0 && (
              <>
                <dt>결정 필요</dt>
                <dd>
                  <ul>
                    {A["결정 필요"].map((x, i) => (
                      <li key={i}>{x}</li>
                    ))}
                  </ul>
                </dd>
              </>
            )}
            {A["확인할 것"]?.length > 0 && (
              <>
                <dt>확인할 것</dt>
                <dd>
                  <ul>
                    {A["확인할 것"].map((x, i) => (
                      <li key={i}>{x}</li>
                    ))}
                  </ul>
                </dd>
              </>
            )}
          </dl>
          <p className="muted impact-meta">
            {card.how}
            {card.model ? " · " + card.model : ""} · {card.created_at.slice(0, 16).replace("T", " ")}
            {card.stale ? " · 기록이 바뀌어 다시 판단이 필요합니다" : ""}
            {card.note ? " · " + card.note : ""}
          </p>
        </div>
      ) : (
        <p className="muted">아직 판단하지 않았습니다. 아래 계산 결과를 근거로 AI 판단을 실행하세요.</p>
      )}
      <details className="impact-details">
        <summary>계산 근거 보기</summary>
        <dl className="impact-facts">
          <dt>회의록 근거</dt>
          <dd>
            “{F["회의록"]["근거 문장"]}” <span className="muted">— {it.meeting_title}</span>
          </dd>
          <dt>일정</dt>
          <dd>
            영향 공정 {F["일정"]["영향 공정"]} · 이 공정 여유 {F["일정"]["이 공정의 여유 (일)"]}일 · 계약 기준 {F["일정"]["계약 기준"]} ·
            지체상금 {F["일정"]["지체상금 표시 (일)"]}/일
          </dd>
          <dt>문제 유형</dt>
          <dd>{it.problem ? `${it.problem.id} ${it.problem.name} (${it.problem.standard || ""})` : "원인·조치 표에 맞는 유형 없음"}</dd>
          {it.similar?.length > 0 && (
            <>
              <dt>다른 프로젝트 해결 이력</dt>
              <dd>
                {it.similar.map((s, i) => (
                  <p key={i}>
                    <b>{s.title}</b> {s.path}
                    <br />
                    <span className="muted">“{s.quote}”</span>
                  </p>
                ))}
              </dd>
            </>
          )}
        </dl>
        <ActionTable F={F} picked={picked} />
      </details>
      {it.kind === "품질" && (
        <div className="impact-inputs">
          <input placeholder="원인 진술 (선택) — 예: 냉각 유량이 부족한 것으로 보임" value={cause} onChange={(x) => setCause(x.target.value)} />
          <input placeholder="효과 없던 조치 (선택)" value={tried} onChange={(x) => setTried(x.target.value)} />
        </div>
      )}
      <div className="impact-actions">
        <button className="button primary" disabled={busy} onClick={run}>
          {busy ? <LoaderCircle size={15} className="spin" /> : card ? <RefreshCw size={15} /> : <Sparkles size={15} />}
          {busy ? "판단 중 (최대 1분)" : card ? "다시 판단" : data.ai_ready ? "AI 판단" : "규칙 판단"}
        </button>
        {err && <span className="bad">{err}</span>}
      </div>
    </article>
  );
}

export function ImpactPage({ pid, projects, api, onPick, openTwin }) {
  const [data, setData] = React.useState(null);
  const [err, setErr] = React.useState("");
  const load = React.useCallback(async () => {
    if (!pid) return;
    setErr("");
    try {
      setData(await api("/v3/projects/" + pid + "/impact"));
    } catch (x) {
      setErr(x.message);
    }
  }, [pid, api]);
  React.useEffect(() => {
    setData(null);
    load();
  }, [load]);
  return (
    <div className="impact-page">
      {pid && (
        <button className="back" onClick={() => onPick("")}>
          <ArrowLeft size={16} />
          프로젝트 목록으로
        </button>
      )}
      <div className="page-heading">
        <div>
          <h1>영향 분석</h1>
          <p>회의록 기록으로 납기·비용 영향을 계산하고, AI가 그 계산 안에서 결론과 조치를 정리합니다.</p>
        </div>
        <div className="impact-heading-tools">
          {pid && (
            <select aria-label="프로젝트 바꾸기" value={pid} onChange={(e) => onPick(e.target.value)}>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          )}
          <button className="button" onClick={openTwin}>
            <Factory size={16} /> 설비 트윈 (데모)
          </button>
        </div>
      </div>
      {!pid ? (
        <section className="impact-card">
          <h2>프로젝트를 고르세요</h2>
          <div className="impact-pick">
            {projects.map((p) => (
              <button key={p.id} className="impact-pick-item" onClick={() => onPick(p.id)}>
                <small>{p.id}</small>
                <b>{p.name}</b>
              </button>
            ))}
          </div>
        </section>
      ) : err ? (
        <p className="error-box" role="alert">
          {err}
        </p>
      ) : !data ? (
        <p role="status">계산하는 중…</p>
      ) : (
        <>
          <PlanPanel data={data} api={api} reload={load} />
          <div className="section-head impact-head">
            <h2>
              결론 카드 <small>{data.issues.length}</small>
            </h2>
            <span className="muted">{data.source_note}</span>
          </div>
          {data.issues.length ? (
            data.issues.map((it) => <IssueCard key={it.event.id} it={it} data={data} api={api} reload={load} />)
          ) : (
            <section className="impact-card">
              <p>
                판단할 품질 문제나 늦춰진 일정 기록이 없습니다. 회의록에서 측정값이 기준을 벗어난 내용은 변경이력의 <b>품질·이슈</b>로,
                날짜가 늦춰진 합의는 <b>일정·납기</b>로 기록되면 여기에 결론 카드가 생깁니다.
              </p>
              <p className="muted">이번 업데이트 전에 분석한 회의록은 회의록 화면에서 다시 분석해야 품질·이슈 기록이 생깁니다.</p>
            </section>
          )}
        </>
      )}
    </div>
  );
}
