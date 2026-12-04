"""v10.2 추출 채점 + 업무 지표.

항목 대응·값 비교는 발표자료_근거_v8.2/재채점_Claude/재채점_스크립트.py 의 규칙을 그대로 옮겼다
(이전 측정 숫자와 비교할 수 있게). 그 위에 검수 업무 지표를 더한다.

사용:
  python score_v102.py --hard 어려운묶음_v1.json --easy 원본양식_정답.json \
      --hard-raw raw_hard.jsonl --easy-raw raw_easy.jsonl [--new 새평가30.json --new-raw raw_new.jsonl] --out 지표.json
"""
import argparse
import collections
import json
import re
import statistics
from pathlib import Path

# ---- 재채점 스크립트의 대응 규칙 (변경 금지) ----
num = lambda s: [x.replace(',', '') for x in re.findall(r'\d+(?:[.,]\d+)?', str(s or ''))]


def nlast(s):
    n = num(s)
    return float(n[-1]) if n else None


def norm(s):
    return re.sub(r'[\s·/()\-]', '', str(s or '')).lower()


def item_ok(t, c):
    ct = norm(c.get('title'))
    for n in [t['item']] + t.get('item_aliases', []):
        n = norm(n)
        if n and ct and (n in ct or ct in n):
            return True
    return False


def val_ok(tv, acc, cv):
    cands = [tv] + list(acc or [])
    if nlast(cv) is None:
        return any(norm(x) == norm(cv) for x in cands if x)
    return any(nlast(x) is not None and abs(nlast(x) - nlast(cv)) < 1e-9 for x in cands)


def st(s):
    s = str(s or '')
    return '합의' if s in ('확정', '합의', '승인') else s
# ---- 여기까지 ----


def load_truth(path, kind):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if kind == 'easy':
        for case in data:
            case['truth'] = [{**row, 'item': row['title'], 'state': st(row['state'])} for row in case['truth']]
        return data
    docs = data if isinstance(data, list) else (data.get('docs') or data.get('documents') or list(data.values())[0])
    return list(docs.values()) if isinstance(docs, dict) else docs


def read_rows(path):
    rows = {}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row['id']] = row
    return rows


def before_kind(t, c):
    """이전 값 오류의 원인 분류 (목표 2-3)."""
    tb, cb = t.get('before'), (c.get('before') or '').strip()
    if tb in (None, ''):
        return 'before_should_be_empty'
    if not cb:
        return 'before_missing'
    if nlast(tb) is not None and nlast(cb) is not None and abs(nlast(tb) - nlast(cb)) < 1e-9:
        return 'ok'
    return 'before_wrong_value'


def after_kind(t, c):
    cv = c.get('after') or ''
    if not str(cv).strip():
        return 'after_missing'
    if nlast(cv) is None and any(nlast(x) is not None for x in [t['after']] + list(t.get('after_accept') or [])):
        return 'after_no_number'
    return 'after_wrong_value'


MATCH = 'greedy'   # 'greedy' = 재채점 규칙 그대로(출력 순서대로), 'best' = 출력 순서와 무관한 최적 대응


def _quality(t, c):
    a = val_ok(t['after'], t.get('after_accept'), c.get('after'))
    b = (not (c.get('before') or '').strip()) if t.get('before') in (None, '') else val_ok(t['before'], [], c.get('before'))
    s = st(c.get('business_state')) in [st(x) for x in (t.get('state_accept') or [t['state']])]
    return a + b + s


def best_assignment(truth, ch):
    """정답 i → (출력 j, 'name'|'value'). 이름 대응을 먼저 최대로, 그다음 값 대응, 그다음 A·B·S 맞은 수가 최대가 되게.
    출력 순서가 바뀌어도 같은 결과가 나온다."""
    from functools import lru_cache
    w = [[(1000 + _quality(t, c), 'name') if item_ok(t, c) else
          ((100 + _quality(t, c), 'value') if val_ok(t['after'], t.get('after_accept'), c.get('after')) else None)
          for c in ch] for t in truth]

    @lru_cache(maxsize=None)
    def go(i, mask):
        if i == len(truth):
            return 0, ()
        best = go(i + 1, mask)
        best = (best[0], (None,) + best[1])
        for j, x in enumerate(w[i]):
            if x and not mask >> j & 1:
                sub = go(i + 1, mask | 1 << j)
                if sub[0] + x[0] > best[0]:
                    best = (sub[0] + x[0], ((j, x[1]),) + sub[1])
        return best
    if len(ch) > 20:   # 너무 많으면 규칙 그대로
        return None
    return dict(enumerate(go(0, 0)[1]))


def score(truth_docs, rows):
    R = collections.Counter()
    per = []
    errors = collections.Counter()
    state_confusion = collections.Counter()
    doc_metrics = []
    for d in truth_docs:
        did = d['id']
        r = rows.get(did)
        ok = bool(r) and r.get('state') == 'ready'
        R['docs'] += 1
        if not ok:
            R['fail_docs'] += 1
            R['truth_in_failed'] += len(d['truth'])
        ch = list(r['changes']) if ok else []
        used = set()
        assigned = best_assignment(d['truth'], ch) if MATCH == 'best' and ok else None
        opt = d.get('optional') or []
        dm = {'id': did, 'outputs': len(ch), 'truth': len(d['truth']), 'fix': 0, 'exclude': 0, 'missed': 0,
              'confirm_only': 0, 'wrong_agree': 0, 'tags': d.get('tags') or [], 'ok': ok,
              'seconds': (r or {}).get('elapsed_seconds')}
        for ti, t in enumerate(d['truth']):
            R['truth'] += 1
            if not ok:
                dm['missed'] += 1
                continue
            R['truth_ok'] += 1
            if assigned is not None:
                j, how = assigned[ti] or (None, None)
            else:
                j = next((i for i, c in enumerate(ch) if i not in used and item_ok(t, c)), None)
                how = 'name'
            if j is None and assigned is None:
                j = next((i for i, c in enumerate(ch) if i not in used and val_ok(t['after'], t.get('after_accept'), c.get('after'))), None)
                how = 'value'
            if j is None:
                per.append({'doc': did, 'item': t['item'], 'result': 'miss',
                            'truth': f"{t['item']}|{t.get('before') or ''}→{t['after']}|{t['state']}"})
                dm['missed'] += 1
                continue
            used.add(j)
            c = ch[j]
            R['tp'] += 1
            R['tp_' + how] += 1
            a = val_ok(t['after'], t.get('after_accept'), c.get('after'))
            b = (not (c.get('before') or '').strip()) if t.get('before') in (None, '') else val_ok(t['before'], [], c.get('before'))
            s = st(c.get('business_state')) in [st(x) for x in (t.get('state_accept') or [t['state']])]
            R['after'] += a
            R['before'] += b
            R['state'] += s
            R['core'] += (a and s)
            R['exact'] += (a and b and s)
            if t['state'] == '합의':
                R['agree_truth_matched'] += 1
                R['agree_state_ok'] += s
            if not a:
                errors[after_kind(t, c)] += 1
            if not b:
                errors[before_kind(t, c)] += 1
            if not s:
                state_confusion[f"{st(t['state'])}→{st(c.get('business_state')) or '(없음)'}"] += 1
            # 업무 지표: 맞은 항목은 '확인'만, 하나라도 틀리면 사람이 '수정'
            if a and b and s:
                dm['confirm_only'] += 1
            else:
                dm['fix'] += 1
            per.append({'doc': did, 'item': t['item'], 'result': f'A{int(a)} B{int(b)} S{int(s)}',
                        'output': f"{c.get('title')}|{c.get('before')}→{c.get('after')}|{c.get('business_state')}",
                        'truth': f"{t['item']}|{t.get('before') or ''}→{t['after']}|{t['state']}",
                        'evidence': c.get('evidence'), 'tier': (c.get('shadow_tier') or {}).get('tier') if isinstance(c.get('shadow_tier'), dict) else c.get('shadow_tier'),
                        'judge': (c.get('state_judge') or {}).get('reason')})
        for i, c in enumerate(ch):
            if i in used:
                continue
            if any(norm(o.get('item')) in norm(c.get('title')) or norm(c.get('title')) in norm(o.get('item'))
                   or val_ok(o.get('after'), [], c.get('after')) for o in opt):
                R['opt'] += 1
                dm['confirm_only'] += 1   # 맞다고 볼 수 있는 부가 항목: 확인만
                continue
            R['fp'] += 1
            per.append({'doc': did, 'item': '!헛짚음', 'result': 'fp', 'output': f"{c.get('title')}|{c.get('before')}→{c.get('after')}|{c.get('business_state')}", 'evidence': c.get('evidence')})
            dm['exclude'] += 1
            if st(c.get('business_state')) == '합의':
                R['fp_agree'] += 1
        for c in ch:
            if st(c.get('business_state')) != '합의':
                continue
            if not any(t['state'] == '합의' and val_ok(t['after'], t.get('after_accept'), c.get('after')) for t in d['truth']):
                if not any(val_ok(o.get('after'), [], c.get('after')) for o in opt):
                    R['wrong_agree'] += 1
                    dm['wrong_agree'] += 1
                    per.append({'doc': did, 'item': '!잘못된 합의', 'result': 'wrong_agree',
                                'output': f"{c.get('title')}|{c.get('before')}→{c.get('after')}"})
        if not d['truth']:
            R['nochange_docs'] += 1
            R['nochange_fp'] += dm['exclude']
        doc_metrics.append(dm)
    return R, per, errors, state_confusion, doc_metrics


def summarize(R, errors, confusion, docs):
    n, tp, fp = R['truth'], R['tp'], R['fp']
    P = tp / (tp + fp) if tp + fp else 0
    Rc = tp / n if n else 0
    secs = [d['seconds'] for d in docs if d['ok'] and d['seconds'] is not None]
    k = len(docs) or 1
    # 업무 지표 (회의록 1건당 평균)
    # 클릭 근사: 확인 1번(맞는 항목), 수정 = 열기+값 고치기+저장 3번, 제외 1번, 놓친 변경 직접 추가 4번
    clicks = sum(d['confirm_only'] + 3 * d['fix'] + d['exclude'] + 4 * d['missed'] for d in docs)
    return {
        'documents': R['docs'], 'failed_documents': R['fail_docs'], 'truth': n,
        'found': tp, 'found_by_name': R['tp_name'], 'found_by_value': R['tp_value'],
        'false_positives': fp, 'optional_outputs': R['opt'],
        'recall': round(Rc, 4), 'precision': round(P, 4),
        'f1': round(2 * P * Rc / (P + Rc), 4) if P + Rc else 0,
        'exact': R['exact'], 'exact_rate': round(R['exact'] / n, 4) if n else 0,
        'after_correct': R['after'], 'before_correct': R['before'], 'state_correct': R['state'],
        'agree_truth_matched': R['agree_truth_matched'], 'agree_state_correct': R['agree_state_ok'],
        'wrong_agreements': R['wrong_agree'],
        'nochange_documents': R['nochange_docs'], 'nochange_false_positives': R['nochange_fp'],
        'value_errors': dict(errors), 'state_confusion': dict(confusion.most_common()),
        'seconds_per_document_mean': round(statistics.mean(secs), 2) if secs else None,
        'seconds_per_document_median': round(statistics.median(secs), 2) if secs else None,
        'business': {
            'fix_per_doc': round(sum(d['fix'] for d in docs) / k, 3),
            'exclude_per_doc': round(sum(d['exclude'] for d in docs) / k, 3),
            'missed_per_doc': round(sum(d['missed'] for d in docs) / k, 3),
            'confirm_only_per_doc': round(sum(d['confirm_only'] for d in docs) / k, 3),
            'review_actions_per_doc': round(clicks / k, 3),
            'docs_without_any_human_change': sum(1 for d in docs if d['ok'] and not (d['fix'] or d['exclude'] or d['missed'])),
            'fix_total': sum(d['fix'] for d in docs), 'exclude_total': sum(d['exclude'] for d in docs),
            'missed_total': sum(d['missed'] for d in docs),
        },
    }


def by_tag(docs):
    tags = collections.defaultdict(lambda: collections.Counter())
    for d in docs:
        for tag in d['tags']:
            c = tags[tag]
            c['docs'] += 1
            c['truth'] += d['truth']
            c['fix'] += d['fix']
            c['exclude'] += d['exclude']
            c['missed'] += d['missed']
            c['wrong_agree'] += d['wrong_agree']
    return {k: dict(v) for k, v in sorted(tags.items())}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--hard')
    p.add_argument('--hard-raw')
    p.add_argument('--easy')
    p.add_argument('--easy-raw')
    p.add_argument('--new')
    p.add_argument('--new-raw')
    p.add_argument('--robust', help='견고성 개발용 묶음 json')
    p.add_argument('--robust-raw')
    p.add_argument('--out', required=True)
    p.add_argument('--per', help='문항별 대조 저장 경로')
    p.add_argument('--match', choices=('greedy', 'best'), default='greedy',
                   help='greedy: 재채점 규칙 그대로(기존 숫자와 비교용), best: 출력 순서와 무관한 최적 대응')
    a = p.parse_args()
    global MATCH
    MATCH = a.match
    result, per_all = {}, {}
    for name, truth, raw, kind in (('easy', a.easy, a.easy_raw, 'easy'), ('hard', a.hard, a.hard_raw, 'hard'),
                                   ('new', a.new, a.new_raw, 'hard'), ('robust', a.robust, a.robust_raw, 'hard')):
        if not (truth and raw):
            continue
        R, per, errors, confusion, docs = score(load_truth(truth, kind), read_rows(raw))
        result[name] = summarize(R, errors, confusion, docs)
        if kind == 'hard':
            result[name]['by_tag'] = by_tag(docs)
        per_all[name] = {'items': per, 'documents': docs}
    if 'easy' in result and 'hard' in result:
        e, h = result['easy'], result['hard']
        tp, n, fp = e['found'] + h['found'], e['truth'] + h['truth'], e['false_positives'] + h['false_positives']
        result['easy+hard'] = {'truth': n, 'found': tp, 'false_positives': fp,
                               'recall': round(tp / n, 4), 'precision': round(tp / (tp + fp), 4) if tp + fp else 0,
                               'wrong_agreements': e['wrong_agreements'] + h['wrong_agreements']}
    result['match'] = MATCH
    Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    if a.per:
        Path(a.per).write_text(json.dumps(per_all, ensure_ascii=False, indent=1), encoding='utf-8')
    for name, r in result.items():
        if name == 'match':
            continue
        if name == 'easy+hard':
            print(f"[합계] 찾음 {r['found']}/{r['truth']} 재현율 {r['recall']:.1%} 정밀도 {r['precision']:.1%} 잘못된 합의 {r['wrong_agreements']}")
            continue
        b = r['business']
        print(f"[{name}] 실패 {r['failed_documents']}/{r['documents']} | 찾음 {r['found']}/{r['truth']} 재현율 {r['recall']:.1%} "
              f"정밀도 {r['precision']:.1%} | 완전 {r['exact']} 새값 {r['after_correct']} 이전값 {r['before_correct']} "
              f"상태 {r['state_correct']} | 합의정답 {r['agree_state_correct']}/{r['agree_truth_matched']} | 잘못된 합의 {r['wrong_agreements']} "
              f"| 초/건 {r['seconds_per_document_mean']} | 1건당 수정 {b['fix_per_doc']} 제외 {b['exclude_per_doc']} 놓침 {b['missed_per_doc']} 동작 {b['review_actions_per_doc']}")


if __name__ == '__main__':
    main()
