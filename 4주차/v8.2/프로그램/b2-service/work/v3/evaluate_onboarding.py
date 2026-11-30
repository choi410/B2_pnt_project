"""브리핑 어시스턴트 비교 평가: 규칙 A(기존 open_issues) / 규칙 B(비고 태그 규칙) / AI(Qwen+e5).

사용법 (b2-service 폴더에서):
  python -B -X utf8 work\\v3\\evaluate_onboarding.py --rules-only   # 모델 없이 규칙만
  python -B -X utf8 work\\v3\\evaluate_onboarding.py                # 세 방식 모두. 실행.cmd로 엔진을 켜 둔 상태에서 실행
  python -B -X utf8 work\\v3\\evaluate_onboarding.py --model small  # 큰 엔진이 있어도 4B로 비교

AI는 서비스와 같은 코드(onboarding.build_state → onboarding.view)를 쓴다. 6개 회의로 상태를 한 번 만들고
기준 회의마다 view로 자른다(뒤 회의의 연결은 기준 시점 판정에 쓰지 않는다).

정답표(PROJECTS)는 HS-2612(지시문을 고칠 때 참고)와 YS-2612(처음 보는 프로젝트) 1~6차 회의록을 사람이 읽고 만든 것이다.
회의 날짜와 줄 id로 항목을 가리키며, 기준 회의(4차 직후 합류, 6차 직후 합류)마다 허용하는 상태를 적었다.
애매한 항목은 두 상태를 모두 허용한다. --project YS-2612처럼 하나만 평가할 수도 있다.
결과는 data/v8/onboarding-eval.json에 저장한다.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

SERVICE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SERVICE))
sys.path.insert(0, str(SERVICE.parent / 'b2-model'))
os.environ.setdefault('B2_STAGE_LOCAL', '1')

from work.v3 import onboarding  # noqa: E402

# 정답표: 회의록을 사람이 읽고 만든 것. (원문 회의 날짜, 줄 id 묶음, 내용, {기준: 허용 상태})
# 두 프로젝트 모두 같은 기준으로 골랐다. 넣은 것: 누가 해야 하는 일, 확인·결정 대기, 보류.
# 뺀 것: 사양 값 요구·변경(변경이력에서 다룸), 이미 확정·완료·합격된 결과, 다음 회의·검수 일정 안내.
# HS-2612는 지시문을 고칠 때 참고한 프로젝트라 점수가 실제보다 좋게 나올 수 있다.
# YS-2612는 지시문을 만들 때 보지 않은 프로젝트(처음 보는 시험지)다.
PROJECTS = {
    'HS-2612': {
        'note': '지시문을 고칠 때 참고한 프로젝트',
        'checkpoints': {'4차 직후 합류': '2027-02-19', '6차 직후 합류': '2027-08-20'},
        'truth': [
            ('2026-12-11', ['L020'], '드럼 리드타임 20주, 조기 발주 필요(12/24)',
             {'4차 직후 합류': ['이후 언급 없음'], '6차 직후 합류': ['이후 언급 없음']}),
            ('2027-01-08', ['L021'], '드럼 연마 조건 포함 1/22 회신',
             {'4차 직후 합류': ['해결됨', '이후 언급 없음'], '6차 직후 합류': ['해결됨', '이후 언급 없음']}),
            ('2027-01-22', ['L016'], 'Ø3,000 대형화 검토',
             {'4차 직후 합류': ['보류', '해결됨'], '6차 직후 합류': ['보류', '해결됨']}),
            ('2027-01-22', ['L017'], 'Ø3,000 천장 높이 확인 필요',
             {'4차 직후 합류': ['해결됨'], '6차 직후 합류': ['해결됨']}),
            ('2027-01-22', ['L021'], '±2% 대응 양극 분할 전류 제어 적용',
             {'4차 직후 합류': ['이후 언급 없음'], '6차 직후 합류': ['해결됨']}),
            ('2027-02-19', ['L014'], 'Ø2,700으로 1,550mm 대응 여부 FAT에서 확인(Ø3,000 보류)',
             {'4차 직후 합류': ['보류', '진행 중'], '6차 직후 합류': ['해결됨', '보류']}),
            ('2027-02-19', ['L017'], '산세 설비 추가 요청',
             {'4차 직후 합류': ['진행 중'], '6차 직후 합류': ['해결됨']}),
            ('2027-05-10', ['L019', 'L020'], '두께 편차 ±2.4% 미달 → 전류 밀도 보정(06/10)',
             {'6차 직후 합류': ['해결됨']}),
            ('2027-05-10', ['L022'], '조건부 합격',
             {'6차 직후 합류': ['해결됨']}),
            ('2027-08-20', ['L020'], 'Ø3,000 대형화는 3호기 증설 시 재검토',
             {'6차 직후 합류': ['보류']}),
        ]},
    'YS-2612': {
        'note': '처음 보는 프로젝트(지시문 작성에 쓰지 않음)',
        'checkpoints': {'4차 직후 합류': '2027-02-03', '6차 직후 합류': '2027-06-30'},
        'truth': [
            # 2차에서 레이저 전환 확정
            ('2026-12-09', ['L015'], '노칭 방식 금형 → 레이저 전환 검토',
             {'4차 직후 합류': ['해결됨'], '6차 직후 합류': ['해결됨']}),
            # 2차 "500W 헤드 납기 10주"는 납기 이야기라 사양서 제출과 다른 일. 제출 여부는 이후 어디에도 없다.
            ('2026-12-09', ['L020'], '레이저 헤드·스캐너 사양서 12/18 제출',
             {'4차 직후 합류': ['이후 언급 없음'], '6차 직후 합류': ['이후 언급 없음']}),
            # 2차에서 "측정은 단면 SEM, 탭 모서리 3점 기준"으로 합의
            ('2026-12-09', ['L023'], 'HAZ 측정 방법 단면 SEM 기준 협의(12/23)',
             {'4차 직후 합류': ['해결됨'], '6차 직후 합류': ['해결됨']}),
            # 4차에서 시험 결과(HAZ 110㎛ 초과)를 회신했고 고객이 100m/min 요청을 철회
            ('2027-01-13', ['L015', 'L016'], '100m/min 상향 요청 → 시험 후 회신(02/03)',
             {'4차 직후 합류': ['해결됨'], '6차 직후 합류': ['해결됨']}),
            # 4차에는 언급 없음, 5차 FAT에서 설치·동작 확인 완료
            ('2027-01-13', ['L018'], '레이저 흄 집진기 신규 추가',
             {'4차 직후 합류': ['이후 언급 없음'], '6차 직후 합류': ['해결됨']}),
            # 4차에서 추가 확정(구현은 이후), 6차 SAT에서 오검출률 합격
            ('2027-01-13', ['L020'], '탭 위치 비전 검사 추가 요청',
             {'4차 직후 합류': ['해결됨', '진행 중'], '6차 직후 합류': ['해결됨']}),
            # 냉각 방식 변경 안에 고객이 할 일(칠러 설치 공간 확보)이 들어 있다. 이후 어디에도 확보 여부가 없다.
            ('2027-02-03', ['L017'], '수랭 칠러 변경 - 칠러 설치 공간 고객 확보',
             {'4차 직후 합류': ['진행 중'], '6차 직후 합류': ['이후 언급 없음']}),
            # 6차 SAT에서 조건 재조정 후 HAZ 72㎛ 합격
            ('2027-04-14', ['L018', 'L019'], 'HAZ 95㎛ 미달 → 레이저 초점·펄스 재조정(05/10)',
             {'6차 직후 합류': ['해결됨']}),
            ('2027-06-30', ['L020'], '노칭기 #2 동일 개조 견적 요청(07/15)',
             {'6차 직후 합류': ['진행 중']}),
        ]},
}


def load(db, code='HS-2612'):
    c = sqlite3.connect(db)
    rows = lambda kind: [json.loads(r[0]) for r in c.execute('SELECT payload FROM records WHERE kind=?', (kind,))]
    project = next((p for p in rows('project') if code in p['name'] and not p.get('deleted_at')), None)
    if project is None:
        raise SystemExit(f'{code} 프로젝트를 찾지 못했습니다.')
    meetings = sorted([m for m in rows('meeting') if m['project_id'] == project['id'] and not m.get('deleted_at') and m.get('lines')],
                      key=onboarding.order_key)
    by = {m['id']: m for m in meetings}
    changes = []
    for e in rows('change_event'):
        m = by.get(e.get('meeting_id'))
        if not m or e.get('review_state') == '제외' or e.get('superseded_by_revision') or e.get('source_revision') != m.get('revision'):
            continue
        refs = {x['id']: x['text'] for x in m['lines']}
        changes.append({**e, 'quotes': [refs[x] for x in e.get('evidence') or [] if x in refs], 'meeting_date': m.get('date', '')})
    changes.sort(key=lambda e: (e.get('effective_date') or e['meeting_date'], e.get('created_at') or ''))
    return project, rows('person'), meetings, changes


# ---------------------------------------------------------------- 규칙 A: 기존 open_issues
def rule_a(meetings, changes):
    from work.v3.open_issues import attach
    data = [{'id': m['id'], 'project_id': m['project_id'], 'title': m['title'], 'date': m['date'],
             'created_at': m.get('created_at'), 'lines': m['lines']} for m in meetings]
    attach(data, changes)
    last = data[-1]['id']
    out = []
    for m in data:
        for issue in m['open_issues']:
            if issue['status'] == 'resolved':
                status = '해결됨'
            elif issue['status'] == 'discussed':
                status = '진행 중'
            elif '보류' in issue['text']:
                status = '보류'
            else:
                status = '진행 중' if m['id'] == last else '이후 언급 없음'
            out.append({'date': m['date'], 'lines': issue['evidence'], 'status': status, 'text': issue['text']})
    return out


# ---------------------------------------------------------------- 규칙 B: 회사 양식의 비고 태그 + 낱말 규칙
_REMARK = re.compile(r'비고\s*([^)·]+)\)')
_TODO = re.compile(r'필요|요청|회신|재검토|확인|조치|보류|적용')
_DONE = re.compile(r'확정|완료|합격')
_NOTICE = re.compile(r'차기\s*회의|^\s*(FAT|SAT)\s*\d')


def remark(text):
    found = _REMARK.search(text)
    return found.group(1).strip() if found else ''


def rule_b(meetings, changes):
    from work.v3.open_issues import keywords, _matches
    out = []
    for i, m in enumerate(meetings):
        for line in onboarding.content_lines(m):
            text, tag = line['text'], remark(line['text'])
            if _NOTICE.search(text) or _DONE.search(tag):
                continue
            if not (tag in ('검토 중', '조치 중', '미달', '보류') or _TODO.search(re.sub(r'\([^()]*\)', '', text))):
                continue
            words = keywords(re.sub(r'\([^()]*\)', '', text))
            later = [(x, l) for x in meetings[i + 1:] for l in onboarding.content_lines(x) if words and _matches(words, l['text'])]
            if not later:
                status = ('보류' if tag == '보류' or '보류' in text else '진행 중') if i == len(meetings) - 1 else '이후 언급 없음'
            else:
                last_text = later[-1][1]['text']
                status = '해결됨' if _DONE.search(remark(last_text) + ' ' + last_text) else '보류' if '보류' in last_text else '진행 중'
            out.append({'date': m['date'], 'lines': [line['id']], 'status': status, 'text': text})
    return out


# ---------------------------------------------------------------- AI: 서비스와 같은 build_state + view
class Memory:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value


def pick_model(choice):
    from work.v3 import onboarding_model
    if not os.environ.get('B2_ENGINE_URL') and onboarding_model.engine_ready('http://127.0.0.1:8786'):
        os.environ['B2_ENGINE_URL'] = 'http://127.0.0.1:8786'   # 4B 엔진이 켜져 있으면 그것을 쓴다
    if choice == 'small':
        return onboarding_model.local_ask(), dict(onboarding.SMALL)
    ask, profile = onboarding_model.select()
    if choice == 'large' and profile['name'] != 'large':
        raise SystemExit('브리핑 엔진(127.0.0.1:8787)이 켜져 있지 않습니다. 실행.cmd로 서비스를 먼저 켜 주세요.')
    return ask, profile


def ai_state(meetings, changes, choice):
    ask, profile = pick_model(choice)
    calls = {'n': 0}

    def counted(*args):
        calls['n'] += 1
        return ask(*args)

    def progress(stage, done, total, detail):
        print(f'  {stage} {done + 1}/{total} {detail}', flush=True)

    print(f'AI 모델: {profile["model"]} ({profile["name"]})', flush=True)
    started = time.perf_counter()
    state = onboarding.build_state(meetings, changes, counted, profile, Memory(), progress)
    return state, {'model': profile['model'], 'seconds': round(time.perf_counter() - started, 1), 'model_calls': calls['n'],
                   'per_meeting_seconds': round((time.perf_counter() - started) / max(1, len(meetings)), 1)}


def ai_items(state, project, people, part, part_changes, role):
    result = onboarding.view(state, part[-1]['id'], role, project, people, part, part_changes)
    items = [{'date': x['date'], 'lines': [x['line']], 'status': x['tracking']['status'], 'text': x['text'],
              'subject': x['subject'], 'reason': x['tracking'].get('reason', '')} for x in result['items']]
    return items, result


def score(found, checkpoint, truth_table=None):
    rows, hit, right = [], 0, 0
    truth = [t for t in (truth_table or PROJECTS['HS-2612']['truth']) if checkpoint in t[3]]
    for date, lines, text, accept in truth:
        match = next((x for x in found if x['date'] == date and set(x['lines']) & set(lines)), None)
        ok = bool(match and match['status'] in accept[checkpoint])
        hit += bool(match); right += ok
        rows.append({'truth': text, 'expected': accept[checkpoint], 'found': bool(match), 'status': match['status'] if match else '-', 'correct': ok})
    keys = {(d, l) for d, ls, _, a in truth for l in ls}
    extra = sum(not any((x['date'], l) in keys for l in x['lines']) for x in found)
    return {'total': len(truth), 'found': hit, 'correct': right, 'extra': extra, 'rows': rows}


def evaluate(code, args):
    spec = PROJECTS[code]
    project, people, meetings, changes = load(args.db, code)
    if any((m.get('analysis_state') or 'ready') != 'ready' for m in meetings):
        print(f'주의: {code} 회의록 중 분석이 끝나지 않은 것이 있습니다. 변경 기록(주제별 경위)이 덜 들어갈 수 있습니다.')
    print(f'\n########## {project["name"]} · {spec["note"]} · 회의록 {len(meetings)}건 · 변경 기록 {len(changes)}건')
    report = {'project': project['name'], 'note': spec['note'], 'checkpoints': {}}
    state = run = None
    if not args.rules_only:
        state, run = ai_state(meetings, changes, args.model)
        report['ai_run'] = run
    for name, date in spec['checkpoints'].items():
        part = [m for m in meetings if (m.get('date') or '') <= date]
        ids = {m['id'] for m in part}
        part_changes = [e for e in changes if e['meeting_id'] in ids]
        print(f'\n=== {name} (회의 {len(part)}건, 기준 {date}) ===')
        methods = {'규칙 A (기존 open_issues)': rule_a(part, part_changes), '규칙 B (비고 태그 규칙)': rule_b(part, part_changes)}
        extra = {}
        if state is not None:
            items, result = ai_items(state, project, people, part, part_changes, args.role)
            methods[f'AI ({run["model"]})'[:24]] = items
            extra = {'topics': result['topics'], 'priorities': result['priorities']}
        report['checkpoints'][name] = {'date': date, 'methods': {}, 'ai_run': extra}
        print(f'{"방식":<24} {"찾은 항목":>8} {"상태까지 맞음":>12} {"정답 밖 항목":>10}')
        for method, found in methods.items():
            s = score(found, name, spec['truth'])
            report['checkpoints'][name]['methods'][method] = {**s, 'items': found}
            print(f'{method:<24} {s["found"]:>5}/{s["total"]:<3} {s["correct"]:>9}/{s["total"]:<3} {s["extra"]:>8}')
        print('\n항목별 (O=상태까지 맞음, △=찾았지만 상태 다름, X=못 찾음)')
        for i, (date_, lines, text, accept) in enumerate([t for t in spec['truth'] if name in t[3]]):
            marks = []
            for method in methods:
                row = report['checkpoints'][name]['methods'][method]['rows'][i]
                marks.append(('O' if row['correct'] else '△' if row['found'] else 'X') + f"({row['status']})")
            print(f'- {text[:28]:<30} 정답 {"/".join(accept[name]):<14} ' + ' | '.join(marks))
        for t in extra.get('topics') or []:
            print(f"  [경위] {t['topic']}: {t['story']}" + (f" (이유: {t['why']})" if t['why'] else ''))
    if run:
        print(f"\nAI 실행: 모델 {run['model']} · 회의 {len(meetings)}건 {run['seconds']}초(회의당 {run['per_meeting_seconds']}초) · 모델 호출 {run['model_calls']}회")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default=str(SERVICE / 'data' / 'v8' / 'workspace.sqlite3'))
    parser.add_argument('--rules-only', action='store_true')
    parser.add_argument('--role', default='전장 설계')
    parser.add_argument('--model', choices=('auto', 'large', 'small'), default='auto')
    parser.add_argument('--project', choices=('all', *PROJECTS), default='all')
    args = parser.parse_args()
    codes = list(PROJECTS) if args.project == 'all' else [args.project]
    report = {code: evaluate(code, args) for code in codes}
    print('\n(서비스에서는 이 계산이 회의 등록 때마다 백그라운드에서 돌고, 브리핑을 열 때는 저장된 결과만 읽습니다.)')
    out = SERVICE / 'data' / 'v8' / 'onboarding-eval.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'저장: {out}')


if __name__ == '__main__':
    main()
