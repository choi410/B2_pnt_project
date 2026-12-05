"""시드 묶음(make_seed.py) → 재학습 데이터 JSONL. build_dataset.py 와 같은 형식·같은 입력 경로를 쓴다.

  python seed_dataset.py --seed seed_v1.json --service <b2-service> --out data/seed_v1.jsonl [--xlsx 출력폴더] [--report 보고.json]

1. 회의록마다 회사 양식 Excel 을 만든다(양식_빈칸.xlsx 에 안건을 4행씩: 제목 / pnt / 고객사 / 빈 줄).
2. 서비스 등록과 같은 경로로 읽는다: service.parse_file → server.lines (L001, L002, …).
3. 정답 항목의 근거 줄 = 그 안건 아래의 발언 줄. 정리(notes)는 안건 상태로 정한다
   (합의·철회 → 결정, 요청·보류 → 논의, 담당·일정이 적힌 줄 → 후속 조치, 시험·측정 결과 → 논의).
4. build_dataset.examples 로 조각을 나누고 fast_ai.joint_messages 로 입력을 만든다(서비스와 같은 지시문).
meta.origin = 'seed' 로 표시한다. 숨김 평가 해시 목록과 겹치면 멈춘다.
"""
import argparse
import hashlib
import json
import sys
from copy import copy
from pathlib import Path

HERE = Path(__file__).resolve().parent
MASTER = HERE / '양식_빈칸.xlsx'
STATE = {'합의': '확정', '요청': '요청', '보류': '보류', '철회': '철회'}


def write_xlsx(d, path):
    from openpyxl import load_workbook
    wb = load_workbook(MASTER)
    ws = wb.active
    ws['P2'] = d['project']; ws['P3'] = '가상 담당자'; ws['I4'] = d['title']; ws['V2'] = d['date']
    ws['E7'] = d['date']; ws['E18'] = d['equipment']
    style = {col: copy(ws[f'{col}22']._style) for col in 'CERTV'}
    row = 21
    for t in d['topics']:
        ws[f'E{row}'] = t['heading'] or None
        ws[f'C{row + 1}'] = 'pnt'; ws[f'E{row + 1}'] = t['pnt'] or None
        ws[f'C{row + 2}'] = '고객사'; ws[f'E{row + 2}'] = t['customer'] or None
        ws[f'R{row + 2}'] = t['owner'] or None; ws[f'T{row + 2}'] = t['due'] or None; ws[f'V{row + 2}'] = t['note'] or None
        if row + 3 > 46:
            for r in range(row, row + 4):
                for col in 'CERTV':
                    ws[f'{col}{r}']._style = copy(style[col])
        row += 4
    wb.save(path)


def topic_lines(d, lines):
    """안건 번호 → 그 안건 아래 발언 줄 ID 목록 (제목 줄 다음부터 다음 제목 전까지)."""
    texts = [x['text'] for x in lines]
    starts = []
    pos = 0
    for t in d['topics']:
        i = texts.index(t['heading'], pos)
        starts.append(i)
        pos = i + 1
    out = []
    for k, i in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        out.append([lines[j]['id'] for j in range(i + 1, end) if lines[j]['text'].startswith('[')])
    return out


def meeting(d, xlsx_dir, parse_file, to_lines):
    path = Path(xlsx_dir) / f"{d['id']}.xlsx"
    write_xlsx(d, path)
    data = path.read_bytes()
    parsed, _ = parse_file(path.name, data)
    lines = to_lines(parsed['source'])
    per_topic = topic_lines(d, lines)
    items, notes = [], []
    text = {x['id']: x['text'] for x in lines}
    by_topic = {}
    for x in d['truth']:
        ev = per_topic[x['topic']]
        if not ev:
            raise SystemExit(f"{d['id']} 안건 {x['topic']} 근거 줄을 찾지 못했습니다.")
        items.append({'title': x['item'], 'category': x['category'], 'before': x['before'], 'after': x['after'],
                      'business_state': STATE[x['state']], 'evidence': ev})
        by_topic.setdefault(x['topic'], []).append(x['state'])
    for k, ev in enumerate(per_topic):
        states = by_topic.get(k)
        if states:
            kind = '결정' if any(s in ('합의', '철회') for s in states) else '논의'
            notes.append({'kind': kind, 'evidence': ev})
        elif any(ch.isdigit() for r in ev for ch in text[r]) and '현행' not in ' '.join(text[r] for r in ev) \
                and '유지' not in ' '.join(text[r] for r in ev) and '그대로' not in ' '.join(text[r] for r in ev):
            notes.append({'kind': '논의', 'evidence': ev[:1]})
        follow = [r for r in ev if '(담당 ' in text[r] and '일정 ' in text[r]]
        if follow:
            notes.append({'kind': '후속 조치', 'evidence': follow})
    bundle = {'summary': [n for n in notes if n['kind'] == '논의'], 'decisions': [n for n in notes if n['kind'] == '결정'],
              'candidates': [n for n in notes if n['kind'] == '후속 조치']}
    m = {'id': d['id'], 'lines': lines, 'reviewed_bundle': bundle, 'fingerprint': hashlib.sha256(data).hexdigest()}
    return m, items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', required=True)
    ap.add_argument('--service', required=True, help='b2-service 폴더')
    ap.add_argument('--out', required=True)
    ap.add_argument('--xlsx', help='만든 Excel 을 남길 폴더(기본: 출력 옆 seed_xlsx)')
    ap.add_argument('--report')
    a = ap.parse_args()
    service = str(Path(a.service).resolve())
    sys.path[:0] = [service, str(HERE.parent)]
    from work.v3.service import parse_file
    from work.v3 import review_log
    from server import lines as to_lines
    import build_dataset
    seed = json.loads(Path(a.seed).read_text(encoding='utf-8'))
    xlsx_dir = Path(a.xlsx or Path(a.out).with_name('seed_xlsx')); xlsx_dir.mkdir(parents=True, exist_ok=True)
    holdout = review_log.holdout_hashes()
    rows, hashes = [], []
    for d in seed['documents']:
        m, items = meeting(d, xlsx_dir, parse_file, to_lines)
        if m['fingerprint'] in holdout:
            raise SystemExit(f"{d['id']} 가 숨김 평가 파일과 같습니다. 멈춥니다.")
        hashes.append(m['fingerprint'])
        for ex in build_dataset.examples(m, items):
            ex['meta'].update(origin='seed', seed_set=seed['meta']['name'])
            rows.append(ex)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    report = {'examples': len(rows), 'documents': len(seed['documents']), 'items': sum(r['meta']['items'] for r in rows),
              'empty_answers': sum(1 for r in rows if r['meta']['items'] == 0),
              'sha256': hashlib.sha256(Path(a.out).read_bytes()).hexdigest(), 'seed_meta': seed['meta']}
    if a.report:
        Path(a.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('examples', 'documents', 'items', 'empty_answers')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
