"""시드 묶음과 평가·숨김 묶음의 겹침을 숫자로만 확인한다(평가 묶음 문장은 출력하지 않는다).

  python check_overlap.py --seed seed_v1.json --eval easy폴더(xlsx) 어려운.json 견고성.json 헛짚음.json 숨김v1.json 숨김v2.json [--out 겹침.json]

- 회사명(프로젝트 첫 단어)이 같은 묶음 수
- 12자 이상 발언 문장이 글자 그대로 같은 수
- 시드 발언 문장마다 평가 문장과의 최대 5글자 조각 겹침(자카드)이 0.6 이상인 수
겹침이 있으면 종료 코드 1. 숨김 묶음 내용은 열어 보지 않고 숫자만 남긴다.
"""
import argparse
import json
import re
import sys
from pathlib import Path


def statements(doc):
    out = []
    for t in doc.get('topics') or []:
        for k in ('pnt', 'customer', 'note'):
            out += [s.strip() for s in re.split(r'\n', t.get(k) or '') if s.strip()]
    for k in ('text', 'source'):           # 쉬운 묶음처럼 문장이 다른 칸에 있는 형식
        if isinstance(doc.get(k), str):
            out += [s.strip() for s in doc[k].splitlines() if s.strip()]
    return out


def docs_of(data):
    return data['documents'] if isinstance(data, dict) else data


def load_eval(path):
    """json 정답 파일, 또는 Excel 회의록 폴더(회의 내용 칸 E 열의 글을 발언으로 읽음)."""
    path = Path(path)
    if path.is_file():
        return docs_of(json.loads(path.read_text(encoding='utf-8')))
    from openpyxl import load_workbook
    out = []
    for f in sorted(path.glob('*.xlsx')):
        ws = load_workbook(f, read_only=True, data_only=True).active
        rows = list(ws.iter_rows(values_only=True))
        texts = [str(r[4]) for r in rows[20:] if len(r) > 4 and r[4]]
        project = next((str(r[15]) for r in rows[1:2] if len(r) > 15 and r[15]), '')
        out.append({'project': project, 'topics': [{'pnt': '\n'.join(texts)}]})
    return out


def grams(s, n=5):
    s = re.sub(r'\s+', '', s)
    return {s[i:i + n] for i in range(max(1, len(s) - n + 1))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', required=True)
    ap.add_argument('--eval', nargs='+', required=True)
    ap.add_argument('--out')
    ap.add_argument('--threshold', type=float, default=0.6)
    a = ap.parse_args()
    seed = docs_of(json.loads(Path(a.seed).read_text(encoding='utf-8')))
    seed_companies = {d['project'].split()[0] for d in seed}
    seed_lines = {s for d in seed for s in statements(d) if len(s) >= 12}
    seed_grams = {s: grams(s) for s in seed_lines}
    result, bad = {}, False
    for path in a.eval:
        ev = load_eval(path)
        companies = {str(d.get('project') or '').split()[0] for d in ev if d.get('project')}
        lines = {s for d in ev for s in statements(d) if len(s) >= 12}
        exact = len(seed_lines & lines)
        eg = [grams(s) for s in lines]
        near = 0
        for s, g in seed_grams.items():
            if any(len(g & h) / len(g | h) >= a.threshold for h in eg if h):
                near += 1
        r = {'eval_documents': len(ev), 'eval_statements': len(lines), 'company_overlap': len(seed_companies & companies),
             'exact_statements': exact, 'near_statements': near}
        result[Path(path).name] = r
        bad |= bool(r['company_overlap'] or exact)
        print(Path(path).name, json.dumps(r, ensure_ascii=False))
    result['seed_statements'] = len(seed_lines)
    if a.out:
        Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
