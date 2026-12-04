"""자동 비교: 새 어댑터를 쓸지 판정한다. 숫자는 score_v102.py 결과(지표.json)를 그대로 읽는다.

  python gate.py --current 현재_지표.json --candidate 후보_지표.json --out gate.json [--sets easy,hard]

통과 조건 (모두):
  1. 후보의 잘못된 합의(wrong_agreements)가 모든 묶음에서 0
  2. 묶음마다 재현율·정밀도가 현재보다 낮지 않음 (--tolerance 로 허용 폭을 줄 수 있으나 기본 0)
  3. 실패 문서가 현재보다 많지 않음
  4. 1건 처리 시간 평균이 현재 + 10초 이내
숨김 평가(new)는 여기서 쓰지 않는다. 마지막 측정에만 쓴다.
"""
import argparse
import json
from pathlib import Path


def judge(current, candidate, sets=('easy', 'hard'), tolerance=0.0, seconds=10.0):
    checks = []
    for name in sets:
        cur, cand = current.get(name), candidate.get(name)
        if not cur or not cand:
            checks.append({'set': name, 'check': 'present', 'ok': False, 'detail': '지표 없음'})
            continue
        checks.append({'set': name, 'check': 'wrong_agreements', 'ok': cand['wrong_agreements'] == 0,
                       'detail': f"{cur['wrong_agreements']} → {cand['wrong_agreements']}"})
        for key in ('recall', 'precision'):
            checks.append({'set': name, 'check': key, 'ok': cand[key] + tolerance >= cur[key],
                           'detail': f'{cur[key]:.4f} → {cand[key]:.4f}'})
        checks.append({'set': name, 'check': 'failed_documents', 'ok': cand['failed_documents'] <= cur['failed_documents'],
                       'detail': f"{cur['failed_documents']} → {cand['failed_documents']}"})
        cs, ns = cur.get('seconds_per_document_mean'), cand.get('seconds_per_document_mean')
        checks.append({'set': name, 'check': 'seconds', 'ok': ns is not None and cs is not None and ns <= cs + seconds,
                       'detail': f'{cs} → {ns}'})
    return {'passed': all(c['ok'] for c in checks), 'checks': checks, 'tolerance': tolerance}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--current', required=True)
    ap.add_argument('--candidate', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--sets', default='easy,hard')
    ap.add_argument('--tolerance', type=float, default=0.0)
    a = ap.parse_args()
    load = lambda p: json.loads(Path(p).read_text(encoding='utf-8'))
    result = judge(load(a.current), load(a.candidate), a.sets.split(','), a.tolerance)
    result.update(current=a.current, candidate=a.candidate)
    Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    for c in result['checks']:
        print(('통과' if c['ok'] else '실패'), c['set'], c['check'], c['detail'])
    print('판정:', '교체 가능' if result['passed'] else '교체하지 않음')


if __name__ == '__main__':
    main()
