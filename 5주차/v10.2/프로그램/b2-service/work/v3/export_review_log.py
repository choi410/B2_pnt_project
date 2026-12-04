"""검수 수정 기록 내보내기 (읽기 전용).

  python -m work.v3.export_review_log --db <workspace.sqlite3> --out 재학습.jsonl      # 재학습용: 가상·비숨김만
  python -m work.v3.export_review_log --db <workspace.sqlite3> --summary              # 회의록별 확인·수정·제외·추가 수

운영 DB는 읽기만 한다(sqlite 읽기 전용 모드). 실제(real) 기록과 숨김 평가(holdout) 기록은 재학습 파일에 넣지 않는다.
"""
import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path

from work.v3 import review_log


def load(db):
    c = sqlite3.connect(f'file:{Path(db).resolve()}?mode=ro', uri=True)
    try:
        return [json.loads(r[0]) for r in c.execute("SELECT payload FROM records WHERE kind='review_log'")]
    finally:
        c.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', required=True)
    ap.add_argument('--out')
    ap.add_argument('--summary', action='store_true')
    a = ap.parse_args()
    rows = load(a.db)
    if a.summary:
        print(json.dumps({'기록 수': len(rows),
                          '출처': Counter(r.get('origin') for r in rows),
                          '숨김 평가': sum(bool(r.get('holdout')) for r in rows),
                          '오류 유형': Counter(t for r in rows for t in r.get('error_types') or []),
                          '회의록별': review_log.summarize(rows)}, ensure_ascii=False, indent=1))
    if a.out:
        keep = list(review_log.export_training(rows))
        with open(a.out, 'w', encoding='utf-8') as f:
            for r in keep:
                f.write(json.dumps(r, ensure_ascii=False) + '\n')
        print(f'재학습용 {len(keep)}줄 / 전체 {len(rows)}줄 → {a.out}')


if __name__ == '__main__':
    main()
