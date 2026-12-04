"""v10.2 측정 결과 분석: 오류 사례 목록과 검수 등급(확인 필요) 맞춤 정도.

  python analyze_v102.py --program <프로그램 폴더>/b2-service --hard 어려운묶음_v1.json --hard-raw <raw.jsonl>
         --easy 원본양식_정답.json --easy-raw <raw.jsonl> --out 분석.json [--label s3]

출력 (분석.json, 화면에는 요약):
  errors  : 값·상태가 틀린 항목, 헛짚은 항목, 놓친 항목. 정답, 모델 출력, 근거 줄 원문을 함께 적는다.
  tiers   : 출력 항목마다 검수 등급(review_tier.assess, 이력 없음 = 한 회의록씩 평가)과 사람이 해야 했을 일
            (확인만/수정/제외)을 맞대어 센 표. 등급 신호(reason code)별로도 센다.
  signals : 후보 신호마다 '사람 일이 필요한 항목'을 얼마나 잘 골라내는지(재현율·정밀도).
대응은 출력 순서와 무관한 최적 대응(score_v102.best_assignment)을 쓴다.
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

import score_v102 as S


def label_outputs(d, ch):
    """출력 j → ('ok'|'fix'|'exclude'|'optional', 정답 t 또는 None)."""
    assigned = S.best_assignment(d['truth'], ch) or {}
    out = {}
    for ti, hit in assigned.items():
        if hit:
            t = d['truth'][ti]
            out[hit[0]] = ('ok' if S._quality(t, ch[hit[0]]) == 3 else 'fix', t)
    opt = d.get('optional') or []
    for j, c in enumerate(ch):
        if j in out:
            continue
        if any(S.norm(o.get('item')) in S.norm(c.get('title')) or S.norm(c.get('title')) in S.norm(o.get('item'))
               or S.val_ok(o.get('after'), [], c.get('after')) for o in opt):
            out[j] = ('optional', None)
        else:
            out[j] = ('exclude', None)
    missed = [d['truth'][ti] for ti, hit in assigned.items() if not hit]
    return out, missed


def _nums(s):
    return [x.replace(',', '') for x in re.findall(r'\d+(?:[.,]\d+)*', str(s or ''))]


def signals_of(c, lines, tier):
    """검수 등급 후보 신호. True면 '사람이 봐야 함' 쪽."""
    refs = {x['id']: str(x.get('text') or '') for x in lines}
    quoted = ' '.join(refs.get(x, '') for x in c.get('evidence') or [])
    after = str(c.get('after') or '')
    judge = c.get('state_judge') or {}
    reask = (c.get('reask') or {}).get('state')
    sig = {
        'tier_human': tier == 'human',
        'tier_not_auto': tier != 'auto',
        'after_number_not_in_evidence': bool(_nums(after)) and _nums(after)[-1] not in _nums(quoted),
        'before_number_not_in_evidence': bool(_nums(c.get('before'))) and _nums(c.get('before'))[-1] not in _nums(quoted),
        'reask_disagrees': bool(reask) and reask != c.get('business_state'),
        'judge_said_agree_but_blocked': judge.get('state') == '합의' and not judge.get('promoted'),
        'several_values': len(set(_nums(after))) > 1 and bool(re.search(r'[,/;·](?!\d)|그\s*외|및', after)),
        'no_evidence': not any(x in refs for x in c.get('evidence') or []),
        'evidence_has_remark': '비고' in quoted,
    }
    sig['any_value_or_evidence'] = sig['after_number_not_in_evidence'] or sig['before_number_not_in_evidence'] or sig['no_evidence'] or sig['several_values']
    sig['value_fixed'] = bool(c.get('value_fix'))
    # v10.2 후보 '꼭 확인' 신호: 다시 물었을 때 상태가 다름, 판단기가 합의라 했지만 규칙이 막음, 값·근거 이상, 값 보정함
    sig['needs_check_v102'] = (sig['reask_disagrees'] or sig['judge_said_agree_but_blocked'] or sig['any_value_or_evidence']
                               or sig['value_fixed'])
    return sig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--program', required=True, help='b2-service 폴더(review_tier를 불러온다)')
    ap.add_argument('--hard')
    ap.add_argument('--hard-raw')
    ap.add_argument('--easy')
    ap.add_argument('--easy-raw')
    ap.add_argument('--robust')
    ap.add_argument('--robust-raw')
    ap.add_argument('--out', required=True)
    ap.add_argument('--label', default='')
    a = ap.parse_args()
    sys.path.insert(0, str(Path(a.program).resolve()))
    from work.v3.review_tier import assess

    report = {'label': a.label, 'sets': {}}
    for name, truth, raw, kind in (('easy', a.easy, a.easy_raw, 'easy'), ('hard', a.hard, a.hard_raw, 'hard'),
                                   ('robust', a.robust, a.robust_raw, 'hard')):
        if not (truth and raw):
            continue
        docs, rows = S.load_truth(truth, kind), S.read_rows(raw)
        errors, tiers = [], collections.Counter()
        by_reason = collections.defaultdict(collections.Counter)
        sig_tab = collections.defaultdict(collections.Counter)
        checks_tab = collections.Counter()
        for d in docs:
            r = rows.get(d['id'])
            if not r or r.get('state') != 'ready':
                continue
            ch, lines = list(r['changes']), r.get('source') or []
            refs = {x['id']: x.get('text') for x in lines}
            labels, missed = label_outputs(d, ch)
            for j, c in enumerate(ch):
                lab, t = labels[j]
                try:
                    tier = assess(c, lines, [], [])
                except Exception as exc:
                    tier = {'tier': 'error', 'reasons': [{'code': type(exc).__name__}]}
                tiers[(tier['tier'], lab)] += 1
                for code in {x['code'] for x in tier['reasons']}:
                    by_reason[code][lab] += 1
                need = lab in ('fix', 'exclude')
                for k, v in signals_of(c, lines, tier['tier']).items():
                    sig_tab[k][('hit' if v else 'pass', 'need' if need else 'fine')] += 1
                if lab in ('fix', 'exclude'):
                    errors.append({
                        'doc': d['id'], 'kind': lab, 'tags': d.get('tags') or [],
                        'truth': None if t is None else {k: t.get(k) for k in ('item', 'before', 'after', 'state', 'after_accept')},
                        'output': {k: c.get(k) for k in ('title', 'before', 'after', 'business_state')},
                        'parts': None if t is None else {
                            'after': S.val_ok(t['after'], t.get('after_accept'), c.get('after')),
                            'before': (not (c.get('before') or '').strip()) if t.get('before') in (None, '') else S.val_ok(t['before'], [], c.get('before')),
                            'state': S.st(c.get('business_state')) in [S.st(x) for x in (t.get('state_accept') or [t['state']])]},
                        'evidence': [(x, refs.get(x)) for x in c.get('evidence') or []],
                        'tier': tier['tier'], 'judge': (c.get('state_judge') or {}).get('reason')})
            flagged = {x for ch_ in (r.get('checks') or []) for x in (ch_.get('lines') or [])}
            codes = [ch_.get('code') for ch_ in (r.get('checks') or [])]
            for t in missed:
                errors.append({'doc': d['id'], 'kind': 'missed', 'tags': d.get('tags') or [],
                               'truth': {k: t.get(k) for k in ('item', 'before', 'after', 'state')},
                               'meeting_checks': codes, 'flagged_lines': sorted(flagged)})
            checks_tab[('missed' if missed else 'clean', 'checked' if codes else 'quiet')] += 1
        sig_report = {}
        for k, tab in sig_tab.items():
            tp, fp = tab[('hit', 'need')], tab[('hit', 'fine')]
            fn = tab[('pass', 'need')]
            sig_report[k] = {'hit_need': tp, 'hit_fine': fp, 'pass_need': fn, 'pass_fine': tab[('pass', 'fine')],
                             'catch_rate': round(tp / (tp + fn), 3) if tp + fn else None,
                             'precision': round(tp / (tp + fp), 3) if tp + fp else None}
        report['sets'][name] = {
            'tier_by_label': {f'{k[0]}/{k[1]}': v for k, v in sorted(tiers.items())},
            'reason_by_label': {k: dict(v) for k, v in sorted(by_reason.items())},
            'signals': sig_report,
            'meeting_checks_by_missed': {f'{k[0]}/{k[1]}': v for k, v in checks_tab.items()},
            'errors': errors,
        }
        kinds = collections.Counter(e['kind'] for e in errors)
        print(f"[{name}] 오류 목록: 수정 {kinds['fix']} 제외 {kinds['exclude']} 놓침 {kinds['missed']}")
        print('  등급×해야 할 일:', report['sets'][name]['tier_by_label'])
        print('  회의록 확인 필요 × 놓친 항목 있는 회의록:', report['sets'][name]['meeting_checks_by_missed'])
        for k, v in sig_report.items():
            print(f"  신호 {k}: 잡음 {v['hit_need']}/{v['hit_need'] + v['pass_need']} (재현 {v['catch_rate']}), 괜히 잡음 {v['hit_fine']}, 정밀 {v['precision']}")
    Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
