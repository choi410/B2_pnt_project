"""Structured minutes require source evidence before a proposal becomes a confirmed value."""
import pytest

from work.v3 import pnt_form
from work.v3.pnt_form import apply_remarks, link_followup_fields


@pytest.mark.parametrize("text, expected", [
    ("흡입 압력을 56 kPa로 변경 바랍니다. (비고 변경)", "요청"),
    ("흡입 압력을 56 kPa로 변경하는 편이 적절합니다. (비고 변경)", "요청"),
    ("흡입 압력을 56 kPa로 변경합니다. (비고 변경)", "요청"),
    ("흡입 압력을 56 kPa로 변경하기로 합의했습니다. (비고 변경)", "확정"),
    ("흡입 압력을 56 kPa로 변경하기로 합의했다.", "확정"),
    ("흡입 압력 56 kPa 변경은 확정되지 않았습니다.", "요청"),
    ("흡입 압력을 56 kPa로 확정하지 않았습니다. (비고 확정)", "요청"),
    ("흡입 압력 56 kPa 변경은 검토 예정, 배출 압력 256 kPa는 확정했습니다.", "요청"),
    ("흡입 압력을 56 kPa로 변경합니다. (비고 확정)", "확정"),
    ("흡입 압력을 56 kPa로 합의할 경우 다시 연락 부탁드립니다.", "요청"),
    ("흡입 압력을 56 kPa로 올리는 안을 보류하기로 결정했습니다.", "보류"),
    ("흡입 압력을 56 kPa로 올리는 안을 취소하기로 합의했습니다.", "철회"),
    ("검사를 마치면 흡입 압력을 56 kPa로 확정합니다.", "요청"),
    ("검사를 마치면, 흡입 압력을 56 kPa로 확정합니다. (비고 확정)", "요청"),
    ("검사를 마친 뒤 흡입 압력을 56 kPa로 확정합니다.", "요청"),
    ("검사를 마쳤습니다. 흡입 압력을 56 kPa로 확정합니다.", "확정"),
    ("전면 흡입 압력을 56 kPa로 확정합니다.", "확정"),
])
def test_confirmation_uses_the_cited_commitment(text, expected):
    line = {"id": "L1", "text": "[고객사] " + text}
    item = {"after": "56 kPa", "business_state": "확정", "evidence": ["L1"]}
    assert apply_remarks([item], [line])[0]["business_state"] == expected


@pytest.mark.parametrize("reply, expected", [
    ("[pnt] 56 kPa로 변경하기로 확정했습니다. (비고 확정)", "확정"),
    ("[pnt] 확정합니다. (비고 확정)", "확정"),
    ("[pnt] 배출 압력 256 kPa 변경을 확정합니다. (비고 확정)", "요청"),
])
def test_reply_requires_approval_for_the_proposed_value(reply, expected):
    lines = [
        {"id": "L1", "text": "[고객사] 흡입 압력을 56 kPa로 변경을 요청합니다. (비고 변경)"},
        {"id": "L2", "text": reply},
    ]
    item = {"after": "56 kPa", "business_state": "요청", "evidence": ["L1"]}
    assert apply_remarks([item], lines)[0]["business_state"] == expected


@pytest.mark.parametrize('proposal, reply, expected', [
    ('[고객사] 전압 상한을 48로 변경 요청합니다.', '[pnt] 그렇게 진행 부탁드립니다. 기존 42 사양은 폐기합니다.', '확정'),
    ('[pnt] 전압 상한을 48로 가시죠.', '[고객사] 네.', '확정'),
    ('[고객사] 전압 상한은 비고에 적은 안으로 제안합니다.', '[pnt] 이의 없습니다. 반영해 주세요. · 비고: 42 V → 48 V', '확정'),
    ('[고객사] 전압 상한을 48 V로 요청합니다.', '[pnt] 절연 시험을 한 다음에 그렇게 진행 부탁드립니다.', '요청'),
    ('[고객사] 전압 상한을 48 V로 요청합니다.', '[pnt] 50 V로 가시죠.', '요청'),
    ('[고객사] 전압 상한을 48 V로 요청합니다.', '[pnt] 네.', '요청'),
    ('[고객사] 전압 상한을 48 V로 요청합니다.', '[고객사] 그대로 하시죠.', '요청'),
])
def test_indirect_commitment_requires_two_parties_and_same_unconditional_proposal(monkeypatch, proposal, reply, expected):
    monkeypatch.setattr(pnt_form, 'INDIRECT_AGREEMENT', True)
    lines = [{'id': 'L1', 'text': proposal}, {'id': 'L2', 'text': reply}]
    item = {'after': '48 V', 'business_state': '요청', 'evidence': ['L1']}
    result, = apply_remarks([item], lines)
    assert result['business_state'] == expected
    assert result['evidence'] == (['L1', 'L2'] if expected == '확정' else ['L1'])


def test_recover_one_work_candidate_from_clear_form_fields():
    lines = [
        {"id": "L1", "text": "[pnt] 안전 점검 자료를 관리반에 공유합니다. (담당 서지안 · 일정 2026-06-10)"},
        {"id": "L2", "text": "[pnt] 현장 점검을 완료했습니다. (담당 서지안 · 일정 2026-06-10)"},
        {"id": "L3", "text": "[pnt] 기록 양식을 배포합니다. (담당 서지안 · 일정 2026-02-30)"},
    ]
    people = {"서지안": "p1"}
    recovered, = link_followup_fields([], lines, people)
    assert (recovered["evidence"], recovered["owner_id"], recovered["due"]) == (["L1"], "p1", "2026-06-10")
    assert len(list(link_followup_fields([recovered], lines, people))) == 1



def test_excluded_request_is_withdrawn_not_confirmed():
    # 2026-12-02: '채택하지 않음' 문장에 확정을 붙였던 가상 회의록에서 4B가 거절된 값을 확정으로 기록했다.
    lines = [
        {"id": "L1", "text": "[고객사 공정기술팀] 라인 속도 110 m/min 대응 요청 (담당 윤서진 · 비고 신규)"},
        {"id": "L2", "text": "[pnt 설계팀] 라인 속도 110 m/min 요청은 끝단 품질을 보증하기 어려워 이번 범위에서 제외 (담당 최인혁 · 비고 제외)"},
    ]
    for evidence in (["L1"], ["L1", "L2"], ["L2"]):
        item = {"after": "110 m/min", "business_state": "확정", "evidence": evidence}
        out = apply_remarks([item], lines)[0]
        assert out["business_state"] == "철회" and out["form_state"] == "제외"


def test_department_speakers_are_one_party():
    assert pnt_form._speaker("[pnt 설계팀] 문장") == pnt_form._speaker("[pnt 품질·CS팀] 문장") == "pnt"
    assert pnt_form._speaker("[고객사 공정기술팀] 문장") == "고객사"
    assert pnt_form.is_statement("[협력사 정밀다이텍] 슬롯다이 입고 지연")
    text = "[pnt 설계팀] 가 (담당 최인혁 · 비고 확정) [고객사 공정기술팀] 나 (담당 윤서진)"
    assert pnt_form.plain_text(text).splitlines()[1].startswith("[고객사 공정기술팀]")
