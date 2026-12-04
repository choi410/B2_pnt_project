"""Read projects by the contents of their registered meeting records."""
from collections import defaultdict
from datetime import date
import re
from typing import NamedTuple

from work.v3 import open_issues
from work.v3.outline import build as build_outline
from work.v3.question_scope import MONTH, in_scope, plan_question
from work.v3.query_intent import label_pattern, leading_aliases, name_key, strip_labels
from work.v3.source_terms import catalog, resolve
from work.v3.topic_search import source_for
from work.v17.evidence_text import content_line, coverage, normalized
from work.v17.retrieval import document_lines, registered_document


USAGE_QUERY = re.compile(
    r'(?P<topic>[^?!.]{2,65}?)(?:을|를)?\s*(?P<actual>실제로\s*)?'
    r'(?:(?:사용|적용|도입|채택)\s*(?:했던|했었던|했는|하였던|된|하는|한|하고\s*있는|중인)|쓴|쓰는)\s*'
    r'프로젝트(?:가|는|를|을)?\s*(?:어떤\s*거야|뭐야|뭐가\s*있어|알려\s*(?:줘|주세요)|'
    r'(?:찾아|보여)\s*(?:줘|주세요)|목록|있(?:어|나요))?'
)
ACTUAL_APPLIED_QUERY = re.compile(
    r'(?P<topic>[^?!.]{2,65}?)(?:을|를)?\s+(?:현장(?:에|에서)?|실제로)\s*'
    r'(?:사용|적용|도입|채택)\s*(?:한|된)\s*(?:곳|프로젝트)(?:만|을|은)?'
    r'(?:\s*(?:보여|알려)\s*(?:줘|주세요))?(?:[.!?]\s*(?:예정|계획)(?:은|을|만)?\s*'
    r'(?:빼|제외해)\s*(?:줘|주세요))?'
)
AGREED_USAGE_QUERY = re.compile(
    r'(?P<topic>[^?!.]{2,65}?)(?:을|를)?\s*(?:사용|적용|도입|채택)\s*하기로\s*'
    r'(?:합의|확정|결정)(?:하거나\s*(?:합의|확정|결정))?\s*한\s*프로젝트(?:들)?(?:만|를|는|가)?\s*'
    r'(?:(?:골라|찾아|보여|알려)\s*(?:줘|주세요)|(?:있어|있나요)|목록)?'
)
MENTION_QUERY = re.compile(
    r'(?:(?:등록된|우리)\s*)?회의\s*(?:록|기록)(?:\s*중|에서|에)\s*'
    r'(?P<topic>[^?!.]{2,65}?)(?:을|를)?\s*(?:언급한|(?:얘기|이야기|언급)(?:가|이)?\s*나온)\s*'
    r'프로젝트(?:가|는|도|를)?\s*'
    r'(?:있(?:어|나요)|(?:알려|찾아|보여)\s*(?:줘|주세요)|목록)?'
)
SUMMARY_QUERY = re.compile(
    r'(?:(?P<name>.+?)\s*)?프로젝트(?:의|를|는|은)?\s*'
    r'(?:(?:전체|전반|핵심|개요|한\s*번에)(?:를|을|만)?\s*)?'
    r'(?:요약|정리)(?:해\s*(?:줘|주세요)|\s*(?:부탁해|부탁해요))?'
)
WHOLE_SUMMARY = re.compile(
    r'(?:(?P<name>(?!각각의\s*회의록|회의록|회의\s*기록)[^?!.,]{1,60}?)\s+)?'
    r'(?:(?:회의록|회의\s*기록)(?:\s*(?:각각|한\s*건씩|별로))?\s*(?:요약|정리)(?:이|가)?\s*'
    r'(?:아니라|말고)\s*|각각의\s*회의록\s*(?:요약|정리)(?:이|가)?\s*(?:아니라|말고)\s*)?'
    r'(?:전체|전반)(?:를|을|적으로)?\s*(?:한\s*번에\s*)?(?:핵심(?:만|을)\s*)?'
    r'(?:요약|정리)(?:해\s*(?:줘(?:요)?|주세요))?')
PRICE_ESTIMATE = re.compile(r'얼마(?:나)?\s*(?:더\s*)?(?:(?:청구|책정)\s*(?:할까|해야|하면|해도)|받을까|받아야)|'
                            r'(?:비용|금액|견적).{0,28}(?:청구|책정)(?:할까|해야|하면)')
PRICE_CHANGE = re.compile(r'바꾸면|변경하면|올리면|늘리면|추가하면|바꿔\s*달라|늘려\s*달라|변경해\s*달라')
OVERVIEW_PREFIX = re.compile(
    r'^(?:(?:지금|현재|최근|요즘|그러면|그럼)\s+)*'
    r'(?:(?:(?P<name>[^?!.]+?)\s*)?프로젝트(?:에서는|에서|에는|의|는|은|를)?\s*)?'
    r'(?:(?:지금|현재|최근|요즘|전체적으로|전반적으로)\s+)*'
)
ISSUE_QUERY = re.compile(
    r'(?:(?:(?:주요|핵심|현재|큰|남은|아직\s*남은|해결해야\s*할)\s*)?'
    r'(?:문제(?:점|\s*사항)?|이슈|리스크|위험\s*(?:요인|요소)|미해결(?:\s*(?:사항|항목|과제))?|'
    r'막힌\s*(?:일|부분|곳)|보류\s*(?:사항|항목)|추가\s*확인(?:할|이\s*필요한)?\s*(?:일|사항|항목)?)'
    r'(?:들이|들은|들|이랑|이나|은|는|이|가|을|를|만)?\s*'
    r'(?:(?:문제점|이슈|리스크)(?:를|는|도)?\s*)?'
    r'(?:좀\s*)?(?:(?:뭐|무엇)(?:야|지|예요|인가요|\s*가?\s*있(?:어|나요)|가\s*남았(?:어|나요))?|'
    r'(?:있|남아\s*있)(?:어|나|나요|습니까)|(?:알려|보여|정리해|요약해)\s*(?:줘|주세요)|뭔가요|뭔지\s*알려\s*(?:줘|주세요))?'
    r'|(?:뭐가|어디서)\s*막히(?:고\s*있|는\s*게\s*있)(?:어|나요))'
)
STATUS_QUERY = re.compile(
    r'(?:진행\s*(?:상황|현황|상태)|(?:전체|전반적인)\s*(?:상황|현황)|현황)(?:은|는|이|가|을|를)?\s*'
    r'(?:어때|어떤(?:가요|데)|어떻게\s*되고\s*있(?:어|나요)|(?:알려|보여|정리해|요약해)\s*(?:줘|주세요))?'
    r'|어떻게\s*(?:진행되고|되고)\s*있(?:어|나요)'
)
ALL_PROJECTS = ('전체', '모든', '각')
PROJECT_REFERENCE = ('이', '그', '해당', '현재', '선택한')
REPEATED = re.compile(
    r'(?:(?:(?:여러|전체|모든|각)\s*프로젝트(?:들)?(?:에서|에|의|마다)?|프로젝트\s*간)\s*)?'
    r'(?:반복(?:해서|적으로)?(?:\s*(?:된|되는|나온|발생한))?|공통(?:으로)?(?:\s*(?:된|되는|나온|발생한))?|되풀이된)\s*'
    r'(?:문제점?|이슈|리스크)(?:들)?(?:은|는|이|가|을|를|도)?\s*'
    r'(?:뭐(?:야|지|가\s*있어)?|(?:있|나왔)(?:어|나요)|(?:알려|보여|정리해)\s*(?:줘|주세요))?'
)
PRIORITY = re.compile(
    r'(?:(?:가장|제일)\s*)?(?:(?:먼저|우선)(?:\s*(?:챙겨야\s*할|확인해야\s*할|확인할|처리해야\s*할|'
    r'처리할|해결할|해야\s*할))?\s*(?:일|문제점?|이슈|작업|조치|항목)?|'
    r'급한\s*(?:일|문제점?|이슈|작업|조치|항목)|우선순위)(?:은|는|이|가|을|를)?\s*'
    r'(?:뭐(?:야|지|부터야)?|있(?:어|나요)|(?:알려|정리해|보여)\s*(?:줘|주세요))?'
)
LEADING_MONTH = re.compile(r'^(?:(?:20\d{2}\s*년\s*)?\d{1,2}\s*월(?:에는|에|의|동안)?|'
                           r'(?:이번|지난)\s*달(?:에는|에|의|동안)?)\s*')
SYMPTOM = r'지연|누락|불량|오류|차질|문제|누설|오작동|장애|고장|파손|변형'
OBSERVED = re.compile(
    rf'(?P<symptom>{SYMPTOM})(?:이|가|은|는)?\s*'
    r'(?:(?:발생|재발|발견)(?:했(?:다|음)|됐(?:다|음)|되었(?:다|음)|함|됨|했으며|됐으며)?(?=[.!?。]|\s*$)'
    r'|(?:남아|계속)\s*(?:있(?:다|음)|된(?:다|다고)|됨)|(?:되고|됐다|되었|임)(?=[.!?。]|\s|$))'
)
INCIDENT_FORM = {
    '오작동': r'오동작(?:이\s*(?:발생|발견))?|오작동|(?:잘못|비정상적으로)\s*(?:작동|동작)',
    '미동작': r'(?:작동|동작)하지\s*않',
    '누설': r'누설|누출(?:이\s*(?:발생|발견))?|샜',
    '지연': r'지연|지체|늦어졌',
    '파손': r'파손|부서졌',
    '변형': r'변형|휘어졌',
    '누락': r'누락|빠졌',
}
INCIDENT_ENDING = r'(?:했다|하였다|됐다|되었다|함|됨|았(?:다|음)|었(?:다|음)|다|음)?'
INCIDENT_PREDICATES = [
    (symptom,re.compile(rf'(?P<target>.+?)\s+(?:{forms}){INCIDENT_ENDING}[.!。]?$'))
    for symptom,forms in INCIDENT_FORM.items()
]
INCIDENT_CONTEXT = re.compile(
    r'^(?:\s*(?:[-•·]|\d+[.)])\s*)?(?:(?:재?점검|검사|시험|확인|테스트)\s*결과\s*[,，:]\s*|'
    r'(?:시운전|가동|작업)\s*중\s*[,，]\s*)?'
)
SUBJECT_PARTICLE = re.compile(r'\s*(?:에서|에서는|에는|은|는|이|가)$')
OUTCOME = re.compile(
    rf'(?P<target>.+?)\s+(?P<symptom>{SYMPTOM}|오동작|누출|미동작)'
    r'(?:\s*(?:문제|현상|증상))?(?:은|는|이|가|을|를)?\s*'
    r'(?:(?P<closed>(?:해결|해소|복구)(?:했다|하였다|됐(?:다|음)|되었(?:다|음)|함|됨))|'
    r'(?:아직\s*|계속\s*|여전히\s*)?(?:미해결(?:이다|임)?|남아\s*있(?:다|음)|'
    r'(?:해결|해소|복구)(?:되지|하지)\s*않(?:았다|음)))\s*[.!。]?$'
)
OUTCOME_ALIASES = {'오동작':'오작동','누출':'누설'}
RECURRED = re.compile(r'재발(?:했|됐|되었|함|됨|[.!。]|$)')
ACTION_SUBJECT = re.compile(
    rf'(?P<target>.+?)\s+(?P<symptom>{SYMPTOM}|오동작|누출|미동작)'
    r'(?:\s*(?:문제|현상|증상))?(?:은|는|이|가|을|를)?\s+'
    r'(?P<action>(?:조치|복구|수리|보완|개선)\s*(?:은|는|을|를)?\s*.+)$'
)
ACTION_DEADLINE = re.compile(
    r'(?:조치|복구|수리|보완|개선)\s*(?:은|는)?\s*'
    r'(?:기한(?:일|은|는|이|가)?\s*[:：]?\s*20\d{2}-\d{2}-\d{2}(?:이(?:다|며)|임)?|'
    r'20\d{2}-\d{2}-\d{2}\s*까지\s*(?:완료|제출|공유|처리|조치|확인|작성|회신)(?:하기로\s*(?:했다|함)|한다|할\s*예정이다))'
    r'\s*[.!。]?$'
)
ACTION_DEADLINE_PENDING = re.compile(
    r'(?:조치|복구|수리|보완|개선)\s*(?:은|는)?\s*기한(?:은|는|이|가)?\s*'
    r'(?:미정(?:이다|임)?|재협의\s*중이다|변경\s*요청이\s*있었다)[.!。]?$'
)
ACTION_PRIORITY_REVOKED = re.compile(
    r'최우선(?:이\s*아니(?:다|라고)|에서\s*제외했(?:다|음)|에서\s*제외됐(?:다|음))|'
    r'우선순위(?:는|가)?\s*(?:미정(?:이다|임)|보류됐(?:다|음))'
)
ACTION_OWNER = re.compile(
    r'(?:조치|복구|수리|보완|개선)\s*(?:담당자?|책임자)(?:은|는|이|가)?\s*[:：]?\s*'
    r'(?P<name>[가-힣]{2,6}?)(?:\s*(?:님|팀장|책임|선임|과장))?(?:이(?:다|며|고)|임)?[.!。]?$'
)
ACTION_OWNER_PENDING = re.compile(
    r'(?:조치|복구|수리|보완|개선)\s*(?:담당자?|책임자)(?:은|는|이|가)?\s*[:：]?\s*'
    r'(?:미정|미지정|없음|검토\s*중|정하지\s*않았다|아직\s*정해지지\s*않았다)(?:이다|임)?[.!。]?$'
)
ASSIGNMENT_REFERENCE = re.compile(
    r'^(?:(?:그럼|그러면)\s+)?(?:(?:그건|그거|그\s*(?:일|조치|항목|업무)|해당\s*(?:조치|업무))'
    r'(?:은|는|의|를)?\s*)?'
)
ASSIGNMENT_BOTH = re.compile(
    r'(?:누가\s*언제\s*까지|언제\s*까지\s*누가|담당자?\s*(?:와|과|이랑|랑|및)\s*기한)'
    r'(?:\s*(?:해야\s*(?:해|하나요)|(?:알려|보여)\s*(?:줘|주세요)))?'
)
ASSIGNMENT_OWNER = re.compile(
    r'(?:누가\s*(?:담당(?:해|하나요)|해(?:야\s*해)?)|담당자?(?:만|는|가|를)?\s*(?:누구(?:야|지|인가요)|'
    r'(?:알려|보여)\s*(?:줘|주세요))?)'
)
ASSIGNMENT_DEADLINE = re.compile(
    r'(?:언제\s*까지(?:야|인가요|\s*해야\s*해)?|(?:조치\s*)?(?:기한|마감일)(?:만|은|이)?\s*'
    r'(?:언제(?:야|지|인가요)|(?:알려|보여)\s*(?:줘|주세요))?)'
)
RECURRING_FOLLOWUPS = ('recurring_issue_status','recurring_issue_priority','recurring_issue_assignment')
RECURRENCE_FOLLOWUP_PREFIX = re.compile(r'^(?:(?:그럼|그러면)\s+)?그\s*중(?:에(?:서)?)?\s*')
PRIORITY_FOLLOWUP = re.compile(
    r'(?:(?:뭐|무엇|어디|어느\s*프로젝트)부터\s*(?:챙겨|확인해|처리해|조치해|해결해)야\s*(?:해|하나요)|'
    r'(?:가장|제일)\s*급한\s*(?:일|건|거|문제)(?:은|는|이|가)?\s*(?:뭐야|뭐지|알려줘))'
)
EARLIEST_DEADLINE = re.compile(
    r'(?:기한|마감(?:일)?)\s*(?:이|가|은|는)?\s*(?:가장|제일)\s*(?:빠른|이른)\s*'
    r'(?:일|건|거|문제|프로젝트)?(?:은|는|이|가)?\s*(?:뭐(?:야|지)|어디(?:야|지)|알려\s*줘)?'
)
STATUS_FOLLOWUP = re.compile(
    r'(?:(?:그럼|그러면)\s+)?(?:(?:그\s*중(?:에(?:서)?)?|그\s*문제들?\s*중(?:에(?:서)?)?)\s*)?'
    r'(?:(?:아직\s*)?(?P<open>미해결(?:인)?|해결\s*(?:안\s*된|되지\s*않은|못\s*한)|'
    r'(?:남아\s*있는|남은)|어느\s*프로젝트(?:에서|에)\s*아직\s*남아\s*있(?:어|나요))|'
    r'(?P<closed>해결\s*(?:된|한)|해소\s*된|조치\s*완료된))\s*'
    r'(?:문제|이슈|건|거|것|프로젝트)?(?:은|는|이|가|들)?\s*'
    r'(?:뭐(?:야|지|가\s*있어)?|있(?:어|나요)|(?:알려|보여)\s*(?:줘|주세요))?'
)
EXPLICIT_PRIORITY = re.compile(
    r'(?:최우선|가장\s*시급|우선순위\s*(?:가\s*)?1\s*순위)'
    r'(?:이다|다|임|로\s*(?:처리|조치|해결|검토)하기로|(?=[.!?]|$))'
)
DEADLINE = re.compile(
    r'(?:기한(?:일|은|는|이|가)?\s*[:：]?\s*(?P<after>20\d{2}-\d{2}-\d{2})|'
    r'(?P<before>20\d{2}-\d{2}-\d{2})\s*까지\s*(?:완료|제출|공유|처리|조치|확인|작성|회신))'
)
DEADLINE_ONLY = re.compile(r'^기한(?:일|은|는|이|가)?\s*[:：]?\s*20\d{2}-\d{2}-\d{2}(?:이(?:다|며)|임)?[.!?]?$')
PROBLEM = (
    OBSERVED.pattern + r'|미해결|미조치|(?:지연|차질)\s*(?:우려|가능성|위험)|(?:리스크|위험)\s*(?:있|남|우려|높)'
)
ISSUE_WORDING = re.compile(
    open_issues.OPEN.pattern.replace(r'다시\s*협의',r'다시\s*협의(?!\s*(?:했|하였|함|(?:를\s*)?완료))')
    .replace('보류',r'보류(?!\s*(?:를|가|는)?\s*(?:해소|해제))')
    + r'|미완료|미승인|미제출|정해지지\s*않|확정할\s*수\s*없|' + PROBLEM
)
CONFIRMED_END = r'\s*(?:했(?:다|음)|하였(?:다|음)|됐(?:다|음)|되었(?:다|음)|함|됨|(?=[.!?。]|$))'
PROBLEM_CLOSED = r'(?:해결|해소|복구|정상화)' + CONFIRMED_END + r'|(?:문제|장애|오류)\s*(?:없음|없다)'
ISSUE_CLOSED = re.compile(PROBLEM_CLOSED + r'|(?:해제|완료|확정|합의|철회|제출|승인)' + CONFIRMED_END)
PROBLEM_CLOSED = re.compile(PROBLEM_CLOSED)
CAUSE = re.compile(r'\s(?:않아(?:서)?|못해서?|때문에|탓에)\s+')
ACTUAL = re.compile(r'(?:사용|적용|가동|생산|압연|운전)\s*(?:했|하였|함|중|하고\s*있)')
PROPOSED = re.compile(r'검토|요청|제안|예정|계획|보류|미정|미적용|미사용|철회|않|못|조건|가능|필요')
AGREED = re.compile(r'합의|확정|유지|기준|결정|하기로')
ADOPTION = re.compile(r'(?:사용|적용|도입|채택)\s*(?:하기로|한다|함|에\s*(?:합의|동의))')
ALTERNATIVES = re.compile(r'대신|제외|말고|후보|비교|(?:중|가운데)\s*(?:하나|택일)')
REPLACEMENT = re.compile(r'\s+(?:대신|말고)\s+')
DECISION_PREFIX = re.compile(r'\s*(?:고객과\s*)?(?:합의|확정|결정)(?:\s*(?:내용|사항))?\s*[:：]\s*')
METHOD_CHOICE = re.compile(
    r'(?P<name>.+?)(?:은|는)\s*(?:(?:그럼|그러면)\s*)?(?:어떤|무슨)\s*방식(?:을|를)?\s*'
    r'(?:쓰|적용하|사용하|도입하|채택하)기로\s*(?:했어|했나요|했지|한\s*거야)')
MENTION_REASON = re.compile(
    r'(?:(?:그럼|그러면)\s*)?(?:그거|그것|그걸)(?:을|를)?\s*왜\s*'
    r'(?:달|추가하|설치하|쓰|적용하)기로\s*(?:했어|했나요|했는데|했지)')
REASON_CUE = re.compile(r'위해|하고자|때문에|때문이|탓에|(?:없|못|않)아서')
USAGE_LABELS = {'actual':'사용·적용 기록', 'agreed':'합의·기준', 'proposed':'요청·검토·계획', 'mention':'관련 기록'}


def price_estimate(question):
    if not (PRICE_ESTIMATE.search(question) or PRICE_CHANGE.search(question) and
            re.search(r'추가\s*(?:비용|금액|견적).{0,18}(?:얼마|어떻게)',question)):
        return None
    return {'query':question,'project_ids':[]}, {
        'kind':'clarification','mode':'price_estimate_inputs','answerable':False,'points':[],'sources':[],
        'message':'추가 청구액을 계산하려면 변경 수량과 기존·변경 단가가 필요해요. 가공비나 운송비를 별도로 청구한다면 그 기준도 알려주세요.',
    }


def intent(question, previous=None):
    text = question.strip().rstrip('?! .')
    summary_text = re.sub(r'^(?:우선|일단|먼저)\s+', '', text)
    if match := MENTION_QUERY.fullmatch(text):
        return {'mode':'project_mention','topic':match['topic'].strip(),'actual':False}
    if match := AGREED_USAGE_QUERY.fullmatch(text):
        return {'mode':'project_usage','topic':match['topic'].strip(),'actual':False,'agreed_adoption':True}
    if match := ACTUAL_APPLIED_QUERY.fullmatch(text):
        return {'mode':'project_usage','topic':match['topic'].strip(),'actual':True}
    if match := USAGE_QUERY.fullmatch(text):
        topic = re.sub(r'\s*(?:을|를)$', '', match['topic']).strip()
        return {'mode':'project_usage','topic':topic,'actual':bool(match['actual'])}
    if match := SUMMARY_QUERY.fullmatch(summary_text):
        return {'mode':'project_summary','name':(match['name'] or '').strip(),'use_context':True}
    if match := WHOLE_SUMMARY.fullmatch(text):
        name = re.sub(r'\s*프로젝트(?:의|를)?$', '', (match['name'] or '').strip())
        prior = (previous or {}).get('job',{}).get('result',{}).get('mode')
        if name or '프로젝트' in text or prior == 'project_summary':
            return {'mode':'project_summary','name':name,'use_context':True}
    period = LEADING_MONTH.match(text)
    overview = text[period.end():] if period else text
    if REPEATED.fullmatch(overview):
        return {'mode':'recurring_issues','month_scoped':bool(period)}
    prefix = OVERVIEW_PREFIX.match(overview)
    name = (prefix['name'] or '').strip()
    subject = overview[prefix.end():]
    if PRIORITY.fullmatch(subject):
        return {'mode':'issue_priority','name':name,'use_context':True,'month_scoped':bool(period)}
    if ISSUE_QUERY.fullmatch(subject):
        return {'mode':'project_issues','name':name,'use_context':True,'month_scoped':bool(period)}
    if STATUS_QUERY.fullmatch(subject):
        return {'mode':'project_summary','name':name,'use_context':True,'month_scoped':bool(period)}
    return None


def recurring_followup(question, previous):
    previous = previous or {}
    job = previous.get('job',{})
    mode = job.get('result',{}).get('mode')
    if mode not in ('recurring_issues',*RECURRING_FOLLOWUPS):
        return None
    text = question.strip().rstrip('?! .')
    subject = RECURRENCE_FOLLOWUP_PREFIX.sub('',text,count=1)
    earliest = bool(EARLIEST_DEADLINE.fullmatch(subject))
    rank = earliest or bool(PRIORITY_FOLLOWUP.fullmatch(subject))
    rank = rank or (subject!=text and bool(PRIORITY.fullmatch(subject)))
    status = STATUS_FOLLOWUP.fullmatch(text)
    fields = ()
    if mode in ('recurring_issue_priority','recurring_issue_assignment'):
        wording = ASSIGNMENT_REFERENCE.sub('',text,count=1)
        if ASSIGNMENT_BOTH.fullmatch(wording):
            fields = ('owner','deadline')
        elif ASSIGNMENT_OWNER.fullmatch(wording):
            fields = ('owner',)
        elif ASSIGNMENT_DEADLINE.fullmatch(wording):
            fields = ('deadline',)
    if not (rank or status or fields):
        return None
    evidence = previous.get('context',{}).get('recurring_evidence',{})
    if mode=='recurring_issues':
        evidence = {}
        for source in job['result'].get('sources',[]):
            meeting = evidence.setdefault(source['meeting_id'],
                {'fingerprint':source['fingerprint'],'line_ids':[]})
            meeting['line_ids'].extend(source['line_ids'])
    next_mode = 'recurring_issue_assignment' if fields else 'recurring_issue_priority' if rank else 'recurring_issue_status'
    return {'mode':next_mode,
            'project_ids':job.get('scope_ids',[]),'closed':bool(status and status['closed']),
            'earliest':earliest,'evidence':evidence,'fields':fields,
            'focus':previous.get('context',{}).get('recurring_focus',[])}


def _named_projects(projects, name):
    key = name_key(name)
    exact = [p for p in projects if key in (name_key(p['name']), name_key(p['id']))]
    return exact or [p for p in projects if any(re.fullmatch(label_pattern(a),name,re.I) for a in leading_aliases(p))]


def _documents(w, c, ids, question, meeting_id, *, month_scoped=False):
    docs = [doc for meeting in w.all_records(c,'meeting') if meeting['project_id'] in ids
            and not meeting.get('deleted_at') and (not meeting_id or meeting['id']==meeting_id)
            and (doc:=registered_document(meeting))]
    # The existing date planner handles a bare month when it qualifies meeting records.
    if month_scoped and (month := MONTH.search(question)):
        plan = plan_question(month.group() + ' 회의록',docs)
    else:
        plan = plan_question(question,docs)
    docs = [doc for doc in docs if in_scope(doc,plan)]
    docs.sort(key=lambda doc:(doc.get('date') or '',doc['meeting_id']),reverse=True)
    return docs, plan


def _evidence(doc):
    lines = document_lines(doc)
    refs = {line['id']:line for line in lines}
    sections = build_outline({'lines':lines})['sections']
    return [(section['kind'],item['text'],[refs[ref] for ref in item['evidence'] if ref in refs])
            for section in sections for item in section['items'] if item['evidence']]


def _kind(text):
    if PROPOSED.search(text):return 'proposed'
    if ACTUAL.search(text):return 'actual'
    if AGREED.search(text):return 'agreed'
    return 'mention'


def _adoption_decision(sentence, lines):
    if not ADOPTION.search(sentence) or ALTERNATIVES.search(sentence) or PROPOSED.search(sentence):
        return False
    if re.search(r'합의|확정|결정|동의',sentence):
        return True
    for line in lines:
        raw = line['text']
        prefix = DECISION_PREFIX.match(raw)
        if prefix and re.split(r'(?<=[.!?。])\s+',raw[prefix.end():],maxsplit=1)[0].strip()==sentence:
            return True
    return False


def _cite(sources,doc,project,lines):
    sid = f'S{len(sources)+1}'
    source = source_for(doc,project,sid,lines)
    source['exact_highlights'] = source['line_ids']
    sources.append(source)
    return sid


def _add(points, sources, doc, project, heading, excerpts):
    lines = list({line['id']:line for _,_,rows in excerpts for line in rows}.values())
    sid = _cite(sources,doc,project,lines)
    text = heading + '\n' + '\n'.join(f'• {label} · {value}' for label,value,_ in excerpts)
    points.append({'text':text,'sources':[sid],'project_id':project['id'],'project_name':project['name'],
                   'verification':'source_quote'})


def _usage(projects, docs, spec, points, sources):
    topic = spec['topic']
    # '방식' identifies what about the process was asked. The process still
    # needs a literal or source-defined match in each cited original sentence.
    process = re.sub(r'\s+방식$', '', topic)
    agreed_adoption = spec.get('agreed_adoption')
    explicit_use = False
    for project in projects:
        scoped = [doc for doc in docs if doc['project_id']==project['id']]
        terms = resolve(process,scoped)
        if terms['message'] or not terms['terms']:continue
        picked = {}
        for doc in scoped:
            for section, text, lines in _evidence(doc):
                if section=='agenda' or not any(content_line(line['text']) for line in lines):continue
                for sentence in re.split(r'(?<=[.!?。])\s+',text):
                    if coverage(sentence,terms['terms'])<1:continue
                    status = _kind(sentence)
                    if spec['actual'] and status!='actual':continue
                    if agreed_adoption:
                        if not _adoption_decision(sentence,lines):continue
                        status = 'agreed'
                    picked.setdefault(status,(doc,USAGE_LABELS[status],sentence,lines))
        for status in USAGE_LABELS:
            if status not in picked:continue
            explicit_use |= status=='actual'
            doc,label,text,lines = picked[status]
            _add(points,sources,doc,project,doc.get('date') or '회의일 미정',[(label,text,lines)])
    if points:
        count = len({p['project_id'] for p in points})
        message = f'‘{topic}’ 관련 기록이 있는 프로젝트는 {count}개예요.'
        if agreed_adoption:
            return f'‘{topic}’을 적용하기로 합의한 기록이 있는 프로젝트는 {count}개예요.'
        if not explicit_use and spec['mode']!='project_mention':
            message += ' 실제 사용 여부는 확인되지 않아 회의록에 적힌 상태를 함께 표시했어요.'
        return message
    target = ('적용하기로 합의한' if agreed_adoption else
              '실제 사용을 명시한' if spec['actual'] else '관련 내용이 적힌')
    return f'조회한 회의록에서 ‘{topic}’ {target} 프로젝트를 확인하지 못했어요.'


def usage_followup(w,c,actor,question,previous,available,project_id=None,meeting_id=None):
    if not previous or meeting_id or previous.get('state')!='done':
        return None
    response = previous.get('job',{}).get('result',{})
    if response.get('mode') not in ('project_mention','project_usage') or not response.get('answerable'):
        return None
    topic = (intent(previous.get('question','')) or {}).get('topic')
    if not topic:
        return None
    wording = question.strip().rstrip('?!. ')
    points, sources = [], []
    if response['mode']=='project_usage' and topic.endswith('방식') and (match:=METHOD_CHOICE.fullmatch(wording)):
        projects = _named_projects(available,match['name'])
        if len(projects)!=1 or project_id and projects[0]['id']!=project_id:
            return None
        project = projects[0]
        docs,_ = _documents(w,c,{project['id']},question,None)
        for doc in docs:
            hits = []
            for section,sentence,lines in _evidence(doc):
                chosen = REPLACEMENT.split(sentence,maxsplit=1)[-1]
                if section!='agenda' and '방식' in chosen and _adoption_decision(chosen,lines):
                    hits.append(('합의·기준',sentence,lines))
            if hits:
                _add(points,sources,doc,project,doc.get('date') or '회의일 미정',hits[:4])
                break
        message = ('등록 회의록에서 확인한 방식 합의예요.' if points else
                   '등록 회의록에서 어떤 방식으로 합의했는지 확인하지 못했어요.')
        mode = 'project_method_decision'
    elif MENTION_REASON.fullmatch(wording):
        from work.v3.conversation_values import presentation_sources
        project_ids = {source['project_id'] for source in response.get('sources',[])}
        if len(project_ids)!=1 or project_id and project_id not in project_ids:
            return None
        project = next((p for p in available if p['id'] in project_ids),None)
        if project is None:
            return None
        refs = [source['id'] for source in response.get('sources',[])]
        term = normalized(topic)
        for source,lines in presentation_sources(w,c,actor,response,refs):
            for line in lines:
                for sentence in re.split(r'(?<=[.!?。])\s+',line['text']):
                    if coverage(sentence,[term])==1 and REASON_CUE.search(sentence):
                        sources.append(source)
                        points.append({'text':sentence,'sources':[source['id']],'project_id':project['id'],
                                       'project_name':project['name'],'verification':'source_quote'})
                        break
                if points:break
            if points:break
        message = ('앞서 찾은 회의록에 기록된 이유예요.' if points else
                   '앞서 확인한 원문에서 그 이유를 찾지 못했어요.')
        mode = 'project_mention_reason'
    else:
        return None
    return ({'query':question,'project_id':project['id'],'project_ids':[project['id']],'label':project['name']},
            {'kind':'documents','mode':mode,'answerable':bool(points),'message':message,'points':points,'sources':sources})


def _summary(projects, docs, points, sources):
    labels = {'decision':'합의·결정', 'pending':'보류·확인 필요', 'discussion':'주요 논의·진행', 'followup':'후속 조치'}
    decision = re.compile(r'(?:합의|확정|승인|결정)(?:했|하였|함|한다|됐|되었|됨)|변경에\s*합의')
    pending = re.compile(r'(?:보류|철회|취소)(?:했|하였|함|됐|되었|됨)|(?:합의|확정|승인)\s*하지\s*않|미정|미합의|가안')
    followup = re.compile(r'까지.{0,45}(?:공유|제출|작성|확인|회신|전달)|(?:진행|확인|실시|시험|점검)하기로\s*했다')
    for project in projects:
        selected = [doc for doc in docs if doc['project_id']==project['id']][:5]
        groups = {key:[] for key in labels}
        seen = set()
        for doc in selected:
            for kind,text,lines in _evidence(doc):
                key = normalized(text)
                if kind in ('agenda','next') or not key or key in seen or not lines or not all(content_line(line['text']) for line in lines):
                    continue
                if pending.search(text):
                    group = 'pending'
                elif decision.search(text) and '예정' not in text:
                    group = 'decision'
                elif kind in ('followup','pending') or followup.search(text):
                    group = 'followup'
                else:
                    group = 'discussion'
                seen.add(key)
                groups[group].append((doc,text,lines))
        for group, label in labels.items():
            entries = groups[group][:3]
            if not entries:
                continue
            by_doc = defaultdict(dict)
            for doc,_,lines in entries:
                by_doc[doc['meeting_id']].update((line['id'],line) for line in lines)
            refs = [_cite(sources,doc,project,list(by_doc[doc['meeting_id']].values()))
                    for doc in selected if doc['meeting_id'] in by_doc]
            text = label + '\n' + '\n'.join(f'• {value}' for _,value,_ in entries)
            points.append({'text':text,'sources':refs,'project_id':project['id'],'project_name':project['name'],
                           'verification':'source_quote'})
    if not points:
        return '조회 범위에서 요약할 수 있는 등록 회의록 본문을 찾지 못했어요.'
    cited = len({source['meeting_id'] for source in sources})
    return f'프로젝트 전체 요약이에요. 등록 회의록 {len(docs)}건 중 {cited}건의 핵심 기록을 묶었어요.'


def _issue_items(projects, docs):
    for project in projects:
        meetings = []
        for doc in docs:
            if doc['project_id'] != project['id']:
                continue
            originals = {line['id']:line for line in document_lines(doc)}
            lines = [dict(line, text=re.sub(r'^[A-Z]{1,2}\d+:\s*', '', line['text']))
                     for line in originals.values()]
            meetings.append({'id':doc['meeting_id'],'date':doc.get('date') or '', 'title':doc['title'],
                             'lines':lines,'doc':doc,'originals':originals,
                             'issues':open_issues.extract(lines, pattern=ISSUE_WORDING)})
        by_id = {m['id']:m for m in meetings}
        for i, meeting in enumerate(meetings):
            later = [m for m in reversed(meetings[:i]) if meeting['date'] and m['date'] > meeting['date']]
            for issue in meeting['issues']:
                if DEADLINE_ONLY.fullmatch(issue['text']):
                    continue
                confirmed = PROBLEM_CLOSED if re.search(PROBLEM,issue['text']) else ISSUE_CLOSED
                clause = CAUSE.split(issue['text'])[-1]
                if clause != issue['text']:
                    # In "A 때문에 B를 확정할 수 없다", a later decision must address B.
                    wording = ISSUE_WORDING.search(clause)
                    subject = open_issues.keywords(clause[:wording.start()]) if wording else []
                    if subject:
                        issue = dict(issue, subjects=[subject])
                state = open_issues.resolve(issue, [meeting, *later], confirmed=confirmed, pattern=ISSUE_WORDING)
                if state['status'] == 'resolved':
                    continue
                if state['status'] == 'discussed' and state['by']['meeting_id']!=meeting['id']:
                    # A later recorded issue will be shown with its own, newer citation.
                    mentioning = by_id[state['by']['meeting_id']]
                    refs = set(state['by']['evidence'])
                    if any(refs.intersection(item['evidence']) for item in mentioning['issues']):
                        continue
                originals = [meeting['originals'][ref] for ref in issue['evidence']]
                yield meeting['doc'], project, issue['text'], originals


def _show_issues(items, points, sources):
    groups = {}
    for doc, project, label, text, lines in items:
        _, _, excerpts = groups.setdefault(doc['meeting_id'], (doc, project, []))
        excerpts.append((label, text, lines))
    for doc, project, excerpts in groups.values():
        _add(points,sources,doc,project,doc.get('date') or '회의일 미정',excerpts)


def _issues(projects, docs, points, sources):
    items = sorted(_issue_items(projects,docs),key=lambda item:item[0].get('date') or '',reverse=True)
    count = len(items)
    shown = min(count,8)
    _show_issues([(doc,p,'추가 확인',text,lines) for doc,p,text,lines in items[:shown]],points,sources)
    if not docs:
        return '조회 범위에 등록된 회의록이 없어서 프로젝트의 문제점을 확인할 수 없어요.'
    if not points:
        return f'등록 회의록 {len(docs)}건에서 현재 남아 있다고 확인할 수 있는 문제점이나 미결 사항을 찾지 못했어요.'
    extra = f' 그중 최근 회의에 기록된 {shown}건을 표시했어요.' if shown < count else ''
    return f'등록 회의록 {len(docs)}건을 살펴보니 추가 확인이 필요한 항목이 {count}건 있어요.' + extra


def _recorded_deadline(text):
    dates = set()
    for match in DEADLINE.finditer(text):
        try:
            dates.add(date.fromisoformat(match['after'] or match['before']))
        except ValueError:
            continue
    return dates


def _priority(projects, docs, points, sources):
    if not docs:
        return '조회 범위에 등록된 회의록이 없어서 우선 챙길 일을 확인할 수 없어요.'
    items = []
    for doc, project, text, lines in _issue_items(projects,docs):
        # Prefer a deadline in the issue itself. Another sentence can supply
        # the date only on the same original line, with one issue on that line.
        deadlines = _recorded_deadline(text)
        if not deadlines and len(lines)==1:
            parts = re.split(r'(?<=[.!?])\s+',lines[0]['text'])
            other = [part for part in parts if part != text and part.strip()]
            if len(other)==1 and DEADLINE_ONLY.fullmatch(other[0]):
                deadlines = _recorded_deadline(other[0])
        due = next(iter(deadlines)) if len(deadlines)==1 else None
        if EXPLICIT_PRIORITY.search(text):
            items.append((0,date.min,doc,project,'회의에서 정한 최우선',text,lines))
        elif due:
            items.append((1,due,doc,project,f'기한 {due.isoformat()}',text,lines))
        else:
            items.append((2,date.max,doc,project,'추가 확인',text,lines))
    if not items:
        return '등록 회의록에서 우선순위를 판단할 수 있는 미결 사항을 찾지 못했어요.'
    items.sort(key=lambda item:item[:2])
    basis = items[0][:2]
    selected = [item[2:] for item in items if item[:2]==basis]
    _show_issues(selected[:8],points,sources)
    if basis[0]==0:
        message = '회의록에서 최우선이라고 명시된 미결 사항이에요.'
    elif basis[0]==1:
        message = '기한이 명시된 미결 사항 중 가장 이른 날짜에 해당하는 일이에요.'
    else:
        message = '미결 사항은 확인했어요. 회의록에서 우선순위나 비교할 기한을 확인하지 못했어요.'
    if len(selected)>8:
        message += f' 해당 항목 {len(selected)}건 중 8건을 표시했어요.'
    return message


def _target_key(text):
    return re.sub(r'\s+','',text).casefold()


def _incident(text):
    clause = INCIDENT_CONTEXT.sub('',text,count=1)
    if match := OBSERVED.search(clause):
        target = clause[:match.start()].strip()
        symptom = match['symptom']
        # "범위 조정의 문제" does not identify a specific symptom.
        if symptom=='문제':
            return None
    else:
        for symptom, pattern in INCIDENT_PREDICATES:
            if match := pattern.fullmatch(clause):
                target = match['target'].strip()
                break
        else:
            return None
    target = SUBJECT_PARTICLE.sub('',target).strip()
    if not re.search(r'[가-힣a-z]',target,re.I):
        return None
    return target, symptom


class RecordedIncident(NamedTuple):
    doc: dict
    project: dict
    text: str
    refs: list
    target: str
    proof: tuple | None
    state: str
    value: str = ''


def _recorded_incidents(projects, docs, *, include_outcomes=False, include_actions=False):
    by_project = defaultdict(list)
    for doc in docs:
        by_project[doc['project_id']].append(doc)
    for project in projects:
        scoped = by_project[project['id']]
        by_id = {doc['meeting_id']:doc for doc in scoped}
        lines = {mid:{row['id']:row for row in document_lines(doc)} for mid,doc in by_id.items()}
        aliases = defaultdict(dict)
        terms, _ = catalog(scoped)
        for term in terms:
            name = term['name']
            canonical = _target_key(name)
            aliases[canonical].setdefault(canonical,(name,None))
            for evidence in term['evidence']:
                mid = evidence['meeting_id']
                proof = (by_id[mid],lines[mid][evidence['line_id']])
                for alias in evidence['aliases']:
                    aliases[_target_key(alias)].setdefault(canonical,(name,proof))
        for doc in scoped:
            for text, refs in open_issues.observed_lines(lines[doc['meeting_id']].values()):
                clause = INCIDENT_CONTEXT.sub('',text,count=1)
                status = OUTCOME.fullmatch(clause) if include_outcomes else None
                action = ACTION_SUBJECT.fullmatch(clause) if include_actions else None
                if status:
                    target = SUBJECT_PARTICLE.sub('',status['target']).strip()
                    symptom = OUTCOME_ALIASES.get(status['symptom'],status['symptom'])
                    fields = [('closed' if status['closed'] else 'open','')]
                elif action and (fields := _action_fields(action['action'])):
                    target = SUBJECT_PARTICLE.sub('',action['target']).strip()
                    symptom = OUTCOME_ALIASES.get(action['symptom'],action['symptom'])
                elif incident := _incident(text):
                    target, symptom = incident
                    fields = [('observed','')]
                else:
                    continue
                target_id = _target_key(target)
                names = aliases.get(target_id,{})
                if len(names)>1:
                    continue
                display, proof = next(iter(names.values())) if names else (target,None)
                key = _target_key(display), symptom
                for state, value in fields:
                    yield key, RecordedIncident(doc,project,text,refs,display,proof,state,value)


def _recurring_groups(projects, docs, evidence=None):
    groups = defaultdict(dict)
    for key, record in _recorded_incidents(projects,docs):
        if evidence is not None:
            cited = evidence.get(record.doc['meeting_id'],{})
            if not any(ref['id'] in cited.get('line_ids',[]) for ref in record.refs):
                continue
        groups[key].setdefault(record.project['id'],record)
    return sorted(((key,rows) for key,rows in groups.items() if len(rows)>1),
                  key=lambda group:len(group[1]),reverse=True)


def _show_incident(record, label, points, sources, *, related=(), text=None):
    by_meeting = {}
    for item in (record,*related):
        by_meeting.setdefault(item.doc['meeting_id'],(item.doc,[]))[1].extend(item.refs)
        if item.proof:
            doc, line = item.proof
            by_meeting.setdefault(doc['meeting_id'],(doc,[]))[1].append(line)
    doc, refs = by_meeting.pop(record.doc['meeting_id'])
    project = record.project
    _add(points,sources,doc,project,doc.get('date') or '회의일 미정',[(label,text or record.text,refs)])
    for doc, refs in by_meeting.values():
        lines = list({line['id']:line for line in refs}.values())
        points[-1]['sources'].append(_cite(sources,doc,project,lines))


def _recurring(projects, docs, points, sources):
    repeated = _recurring_groups(projects,docs)
    if not repeated:
        if not docs:
            return '조회 기간에 등록된 회의록이 없어요.'
        return '조회한 회의록에서 여러 프로젝트에 공통으로 기록된 문제를 확인하지 못했어요.'
    for (_,symptom),rows in repeated[:8]:
        display = next(iter(rows.values())).target
        label = f'{display} {symptom} · {len(rows)}개 프로젝트'
        for record in rows.values():
            _show_incident(record,label,points,sources)
    extra = ' 그중 8개를 표시했어요.' if len(repeated)>8 else ''
    return f'여러 프로젝트에 공통으로 기록된 문제 {len(repeated)}개를 찾았어요.' + extra


def _action_fields(text):
    parts = re.split(r'(?:[,;/]\s*|(?:이고|이며)\s*)(?=기한|담당|책임자)',text)
    action = re.match(r'조치|복구|수리|보완|개선',text)[0]
    fields = []
    for part in [parts[0],*(f'{action} {part}' for part in parts[1:])]:
        if ACTION_PRIORITY_REVOKED.search(part):
            fields.append(('priority_pending',''))
        elif EXPLICIT_PRIORITY.search(part):
            fields.append(('priority',''))
        elif ACTION_DEADLINE.fullmatch(part) and len(dates := _recorded_deadline(part))==1:
            fields.append(('deadline',dates.pop().isoformat()))
        elif ACTION_DEADLINE_PENDING.fullmatch(part):
            fields.append(('deadline_pending',''))
        elif ACTION_OWNER_PENDING.fullmatch(part):
            fields.append(('owner_pending',''))
        elif match := ACTION_OWNER.fullmatch(part):
            fields.append(('owner',match['name']))
    return fields


def _eligible_actions(actions, key, issue, since, last_closed):
    return [record for record in actions[key,issue.project['id']]
            if (day := record.doc.get('date','')) and day>=since and day>last_closed]


def _latest_action(records, field):
    eligible = [r for r in records if r.state in (field,f'{field}_pending')]
    return [r for r in eligible if r.doc['date']==eligible[0].doc['date']] if eligible else []


def _recurring_priority(open_items, actions, spec, points, sources, focus):
    ranking = []
    for key, issue, since, last_closed in open_items:
        eligible = _eligible_actions(actions,key,issue,since,last_closed)
        if not spec['earliest']:
            newest_priority = _latest_action(eligible,'priority')
            if newest_priority and all(r.state=='priority' for r in newest_priority):
                ranking.append((0,date.min,key,issue,newest_priority[0]))
                continue
        newest = _latest_action(eligible,'deadline')
        due = {r.value for r in newest}
        if len(due)==1 and all(r.state=='deadline' for r in newest):
            ranking.append((1,date.fromisoformat(due.pop()),key,issue,newest[0]))
    if not open_items:
        return '앞에서 본 문제 중 미해결·재발이 확인된 항목이 없어요. 이후 상태가 확인되지 않은 항목은 우선순위 비교에서 제외했어요.'
    if not ranking:
        for (_,symptom), issue, _, _ in open_items[:8]:
            _show_incident(issue,f'{issue.target} {symptom} · 미해결·재발 기록',points,sources)
        if len(open_items)==1:
            key, issue, _, _ = open_items[0]
            focus.append([issue.project['id'],*key])
        basis = '비교할 조치 기한을' if spec['earliest'] else '조치 우선순위나 비교할 기한을'
        return f'미해결·재발은 확인했어요. 회의록에서 {basis} 찾지 못했어요.'
    ranking.sort(key=lambda item:item[:2])
    level, due = ranking[0][:2]
    selected = [item for item in ranking if item[:2]==(level,due)]
    basis = '회의에서 정한 최우선' if level==0 else f'조치 기한 {due.isoformat()}'
    for _,_,key,issue,action in selected[:8]:
        _show_incident(action,f'{issue.target} {key[1]} · {basis}',points,sources,related=(issue,))
        focus.append([issue.project['id'],*key])
    message = '회의록에서 조치를 최우선으로 정한 미결 사항이에요.' if level==0 else (
        '확인된 미결 사항 중 기한이 명시된 항목을 비교했어요. 조치 기한이 가장 이른 항목이에요.')
    if len(selected)>8:
        message += f' 해당 항목 {len(selected)}건 중 8건을 표시했어요.'
    return message


def _recurring_assignment(open_items, actions, spec, points, sources, focus):
    if not spec['focus']:
        return '어느 조치의 담당자나 기한을 확인할까요? 먼저 챙길 항목을 골라 주세요.'
    selected = {tuple(item) for item in spec['focus']}
    labels = {'owner':'담당자','deadline':'조치 기한'}
    for key, issue, since, last_closed in open_items:
        reference = [issue.project['id'],*key]
        if tuple(reference) not in selected:
            continue
        records = _eligible_actions(actions,key,issue,since,last_closed)
        details, evidence = [], []
        for field in spec['fields']:
            newest = _latest_action(records,field)
            values = {record.value for record in newest}
            if not newest:
                value = '기록 미확인'
            elif len(values)>1:
                value = '같은 날 기록이 달라 확인 필요'
            else:
                value = next(iter(values)) or '미정'
            details.append(f'{labels[field]} {value}')
            evidence.extend(newest)
        record, *related = evidence or [issue]
        _show_incident(record,f'{issue.target} {key[1]}',points,sources,related=related,text=' · '.join(details))
        focus.append(reference)
    if not points:
        focus.extend(spec['focus'])
        return '앞서 선택한 조치에서 지금도 미해결·재발 상태인 항목을 확인하지 못했어요.'
    return '앞서 본 조치에 대해 최신 회의록에서 확인한 내용이에요.'


def _recurring_status(projects, original_docs, current_docs, spec, points, sources, focus):
    groups = _recurring_groups(projects,original_docs,spec['evidence'])[:8]
    if not groups:
        return '앞 답변에서 이어서 확인할 수 있는 공통 문제를 찾지 못했어요.'
    rank = spec['mode']=='recurring_issue_priority'
    assignment = spec['mode']=='recurring_issue_assignment'
    history, actions = defaultdict(list), defaultdict(list)
    for key, record in _recorded_incidents(projects,current_docs,include_outcomes=True,include_actions=rank or assignment):
        bucket = history if record.state in ('observed','open','closed') else actions
        bucket[key,record.project['id']].append(record)
    by_state = defaultdict(list)
    open_items = []
    for key, seeds in groups:
        for pid, seed in seeds.items():
            since = seed.doc.get('date')
            known = [record for record in history[key,pid] if since and (record.doc.get('date') or '')>=since]
            if not known:
                by_state['unknown'].append((key,seed))
                continue
            newest_date = known[0].doc['date']
            newest = [record for record in known if record.doc['date']==newest_date]
            closed = next((record for record in newest if record.state=='closed'),None)
            issue = next((record for record in newest if record.state=='open'),None)
            issue = issue or next((record for record in newest if record.state=='observed'),None)
            if closed and issue:
                by_state['conflict'].append((key,issue,closed))
            elif closed:
                by_state['closed'].append((key,closed))
            elif issue.state=='open' or newest_date>since or RECURRED.search(issue.text):
                by_state['open'].append((key,issue))
                last_closed = next((r.doc['date'] for r in known if r.state=='closed'),'')
                open_items.append((key,issue,since,last_closed))
            else:
                by_state['unknown'].append((key,seed))
    if rank:
        return _recurring_priority(open_items,actions,spec,points,sources,focus)
    if assignment:
        return _recurring_assignment(open_items,actions,spec,points,sources,focus)
    states = ('closed',) if spec['closed'] else ('open','conflict','unknown')
    labels = {'open':'미해결·재발 기록', 'closed':'해결 확인', 'unknown':'이후 상태 미확인',
              'conflict':'같은 날짜에 발생과 해결이 모두 기록됨'}
    for state in states:
        for (_,symptom), *records in by_state[state]:
            for record in records:
                _show_incident(record,f'{record.target} {symptom} · {labels[state]}',points,sources)
    counts = {state:len(by_state[state]) for state in labels}
    uncertain = counts['unknown']+counts['conflict']
    return (f'앞서 본 공통 문제를 프로젝트별로 확인했어요. 미해결·재발 기록 {counts["open"]}건, '
            f'해결 확인 {counts["closed"]}건, 현재 상태 미확인 {uncertain}건이에요.')


def answer(w,c,actor,question,spec,available,project_id=None,meeting_id=None,*,previous=None):
    available = [p for p in available if not p.get('deleted_at') and actor['id'] in p['members']]
    mode = spec['mode']
    if mode in ('project_summary','project_issues','issue_priority'):
        name = spec['name']
        broad = name in ALL_PROJECTS
        if name in PROJECT_REFERENCE:
            name = ''
        projects = _named_projects(available,name) if name and not broad else available
        if meeting_id:
            meeting = w.read(c,'meeting',meeting_id)
            project_id = project_id or meeting['project_id']
        if spec.get('use_context') and not (name or broad or project_id) and previous:
            from work.v3.conversation_context import result_entities
            context = previous.get('context',{})
            cited, _ = result_entities(previous)
            active = context.get('project_id') or context.get('exploration',{}).get('pinned_id')
            if not active and len(cited)==1 and context.get('project_ids')==cited:
                active = cited[0]
            if active:
                projects = [p for p in projects if p['id']==active]
        if project_id:
            selected = w.project(c,project_id,actor)
            projects = [p for p in projects if p['id']==selected['id']]
        if len(projects)!=1 and not broad:
            choices = [{'id':p['id'],'name':p['name']} for p in projects]
            message = {'project_issues':'어느 프로젝트의 문제점을 확인할까요?',
                       'issue_priority':'어느 프로젝트의 우선순위를 확인할까요?',
                       'project_summary':'어느 프로젝트를 요약할까요?'}[mode]
            if not choices:
                message = '조회할 프로젝트를 찾지 못했어요. 프로젝트 이름이나 코드를 확인해 주세요.'
            return available, {'kind':'clarification','mode':spec['mode'],'answerable':False,
                               'message':message,'projects':choices,'points':[],'sources':[]}
    elif mode=='recurring_issues':
        projects = available
    elif mode in RECURRING_FOLLOWUPS:
        projects = [p for p in available if p['id'] in spec['project_ids']]
    else:
        projects = [w.project(c,project_id,actor)] if project_id else available

    docs,plan = _documents(w,c,{p['id'] for p in projects},strip_labels(question,projects),meeting_id,
                           month_scoped=spec.get('month_scoped',False))
    points, sources = [], []
    focus = []
    if plan.get('message'):
        message=plan['message']
    elif spec['mode']=='project_summary':
        message=_summary(projects,docs,points,sources)
    elif spec['mode']=='project_issues':
        message=_issues(projects,docs,points,sources)
    elif mode=='issue_priority':
        message=_priority(projects,docs,points,sources)
    elif mode=='recurring_issues':
        message=_recurring(projects,docs,points,sources)
    elif mode in RECURRING_FOLLOWUPS:
        previous_docs = [doc for doc in docs if
                         spec['evidence'].get(doc['meeting_id'],{}).get('fingerprint')==doc['fingerprint']]
        cutoff = w.now()[:10]
        docs = [doc for doc in docs if (doc.get('date') or '')<=cutoff]
        message = _recurring_status(projects,previous_docs,docs,spec,points,sources,focus)
    else:
        message=_usage(projects,docs,spec,points,sources)
    notice = plan.get('notice') or '접근 가능한 등록 회의록을 대상으로 조회했어요.'
    if spec['mode']=='project_summary' and any(sum(doc['project_id']==p['id'] for doc in docs)>5 for p in projects):
        notice += ' 프로젝트당 최근 5건의 본문을 확인했어요.'
    if mode in ('project_issues','issue_priority'):
        notice += ' 이후 회의록에서 같은 항목의 해결이나 확정이 확인된 경우 제외했어요.'
    if mode=='recurring_issues':
        notice += ' 회의록의 대상명, 원문에 정의된 별칭, 함께 기록된 증상을 비교했어요.'
    if mode in RECURRING_FOLLOWUPS:
        notice += ' 앞 답변에 나온 문제에 대해 이후 등록 회의록까지 확인했어요.'
    return projects, {'kind':'documents','mode':spec['mode'],'answerable':bool(points),'points':points,'sources':sources,
                      'message':message,'notice':notice,'searched_projects':len(projects),'searched_meetings':len(docs),
                      **({'_recurring_focus':focus} if focus else {})}
