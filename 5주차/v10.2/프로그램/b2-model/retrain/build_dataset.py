"""검수 끝난 가상 회의록 → 재학습 데이터(JSONL, 대화 형식).

  python build_dataset.py --db <workspace.sqlite3> --service <b2-service 폴더> --out 데이터.jsonl [--report 보고.json]

넣는 회의록 (하나라도 어기면 뺀다):
  - 프로젝트 data_origin 이 'virtual' (표시 없는 프로젝트는 실제 자료로 보고 넣지 않는다)
  - 원본 파일 해시가 숨김 평가 목록(holdout_hashes.txt)에 없음
  - 살아 있는 변경 항목이 모두 사람 손을 거침(검토 전 0건) — 반쯤 검수한 회의록은 정답이 아니다
정답(assistant) = 사람이 확인·수정·추가한 항목(제외한 것은 뺀다) + 그 회의록의 정리(notes).
입력(system·user) = 서비스와 같은 fast_ai.joint_messages. 문장 단위 입력을 쓰는 회의록은 근거 줄도 문장 ID로 바꾼다.
DB는 읽기 전용으로 연다.
"""
import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

STATE = {'확정': '확정', '요청': '요청', '보류': '보류', '철회': '철회'}


def load(db):
    c = sqlite3.connect(f'file:{Path(db).resolve()}?mode=ro', uri=True)
    try:
        rows = {}
        for kind, payload in c.execute("SELECT kind,payload FROM records WHERE kind IN ('project','meeting','change_event')"):
            rows.setdefault(kind, []).append(json.loads(payload))
        return rows
    finally:
        c.close()


def examples(m, items):
    """서비스처럼 회의록을 조각(chunks)으로 나눠 조각마다 한 예. 앞 회의 항목 이름(topics)은 서비스처럼 넘기지 않는다."""
    from work.v3 import fast_ai
    from work.v3.service import chunks
    from work.v17.change_categories import category_names
    bundle = m.get('reviewed_bundle') or m.get('v3_bundle') or {}
    points = [('추가 확인' if pt.get('kind') == '확인사항' else kind, pt.get('evidence') or [])
              for kind, key in (('논의', 'summary'), ('결정', 'decisions'), ('후속 조치', 'candidates'))
              for pt in bundle.get(key) or []]
    out = []
    for group in chunks(m['lines']):
        ids = {x['id'] for x in group}
        lines, back = fast_ai._sentence_lines(group)
        forward = {}
        for sid, line in (back or {}).items():
            forward.setdefault(line, []).append(sid)
        cite = lambda refs: [s for r in refs if r in ids for s in (forward.get(r) or [r])]
        mine = [e for e in items if set(e.get('evidence') or []) & ids]
        changes = [[None, e['title'], e['category'], e.get('before') or '', e.get('after') or '',
                    STATE[e['business_state']], cite(e.get('evidence') or [])] for e in mine]
        notes = [[kind, cite(refs)] for kind, refs in points if cite(refs)]
        answer = json.dumps({'notes': notes[:12], 'changes': changes[:12]}, ensure_ascii=False, separators=(',', ':'))
        out.append({'messages': fast_ai.joint_messages(lines, [], category_names([])) + [{'role': 'assistant', 'content': answer}],
                    'meta': {'meeting_id': m['id'], 'file_sha256': m.get('fingerprint'), 'items': len(changes),
                             'sentences': bool(back), 'extraction_version': fast_ai.VERSION,
                             'origin': 'virtual'}})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', required=True)
    ap.add_argument('--service', required=True, help='b2-service 폴더')
    ap.add_argument('--out', required=True)
    ap.add_argument('--report')
    a = ap.parse_args()
    sys.path.insert(0, str(Path(a.service).resolve()))
    from work.v3 import review_log
    rows = load(a.db)
    projects = {p['id']: p for p in rows.get('project', [])}
    meetings = [m for m in rows.get('meeting', []) if not m.get('deleted_at') and m.get('analysis_state') == 'ready']
    events = [e for e in rows.get('change_event', []) if not e.get('superseded_by_revision')]
    holdout = review_log.holdout_hashes()
    skipped, kept = Counter(), []
    for m in sorted(meetings, key=lambda m: (m.get('date') or '', m.get('created_at') or '')):
        p = projects.get(m['project_id']) or {}
        if p.get('data_origin') != 'virtual':
            skipped['실제 또는 표시 없음'] += 1
            continue
        if (m.get('fingerprint') or '').lower() in holdout:
            skipped['숨김 평가'] += 1
            continue
        mine = [e for e in events if e['meeting_id'] == m['id']]
        if any(e.get('review_state') == '검토 전' for e in mine):
            skipped['검수 안 끝남'] += 1
            continue
        kept.extend(examples(m, [e for e in mine if e.get('review_state') == '확인됨']))
    with open(a.out, 'w', encoding='utf-8') as f:
        for row in kept:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    report = {'examples': len(kept), 'skipped': dict(skipped), 'items': sum(r['meta']['items'] for r in kept),
              'sha256': hashlib.sha256(Path(a.out).read_bytes()).hexdigest()}
    if a.report:
        Path(a.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
