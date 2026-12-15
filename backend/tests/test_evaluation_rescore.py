"""저장된 실제 응답 재채점(이슈 49). 새 API 호출 없이 `raw_parts`의 인용 본문(`cited_text`)을 인용 문단 글로 삼아 인용 대조를 다시 돌린다. 이 시험은 네트워크도 DB도 쓰지 않는다."""

import io
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from evaluation import rescore

CHUNK = "kh:chunk:a322bde5-da5e-4ca8-8d7c-742a95caf36d"
TRAVEL = "국내 출장을 마친 직원은 복귀일부터 영업일 기준 5일 이내에 출장비를 정산해야 한다. 기한을 넘기면 정산이 다음 달 급여일로 이월된다."
SALES = "연 매출이 10억 원 이상인 거래처는 최근 1년 이내에 발급된 신용평가서를 추가로 제출한다."
ORDER = "발주 금액이 500만 원을 넘으면 대표이사의 사전 승인을 받아야 하며, 승인 없이 발주한 건은 대금을 지급하지 않는다."


def part(text, cited_text=None, source=CHUNK, start=0, end=1):
    citations = [] if cited_text is None else [{"source": source, "cited_text": cited_text, "search_result_index": 0, "start_block_index": start, "end_block_index": end}]
    return {"text": text, "citations": citations}


def record(case, parts, *, stage="sweep", category="followup", reason="CITATION_CHECK_FAILED", turns=None):
    return {"stage": stage, "arm": "medium", "case_id": case, "category": category, "turns": turns, "status": "evidence_only" if reason == "CITATION_CHECK_FAILED" else "answered", "reason": reason, "raw_parts": parts}


CLAUSE = record("F01", [part("네, 연 매출이 10억 원 이상인 거래처는 "), part("신용평가서를 추가로 제출합니다.", SALES)])
CONCLUSION = record("F02", [part("발주 금액이 500만 원을 넘으면 대표이사의 사전 승인을 받아야 합니다.", ORDER), part(" 따라서 700만 원짜리 물품은 대표이사의 사전 승인을 받아야 합니다.")])
MIXED = record("F03", [part("네, 연 매출이 10억 원 이상인 거래처는 "), part("신용평가서를 추가로 제출합니다.", SALES), part(" 따라서 700만 원이 됩니다.")])
FINE = record("F04", [part("정산은 5일 이내에 해야 합니다.", TRAVEL)], reason="GENERATED")


def test_a_clause_next_to_a_cited_part_flips_a_failed_call_to_accepted_and_is_listed_with_its_support():
    result = rescore.rescore_record(CLAUSE)

    assert result.before_ok is False and result.after_ok is True and result.flipped
    [accepted] = result.accepted
    assert accepted.text == "네, 연 매출이 10억 원 이상인 거래처는 "
    assert accepted.support == SALES  # 글자 그대로 들어 있던 인용 문단
    assert accepted.report.head == "네," and accepted.report.paragraph_index == 0


def test_a_conclusion_sentence_keeps_the_call_failed_and_accepts_nothing():
    result = rescore.rescore_record(CONCLUSION)

    assert result.before_ok is False and result.after_ok is False and not result.flipped and result.accepted == []


def test_a_supported_clause_in_a_call_that_still_has_a_claim_is_listed_but_does_not_flip_the_call():
    result = rescore.rescore_record(MIXED)

    assert result.after_ok is False and not result.flipped
    assert [a.text for a in result.accepted] == ["네, 연 매출이 10억 원 이상인 거래처는 "]


def test_a_call_that_already_passed_is_not_flipped():
    result = rescore.rescore_record(FINE)

    assert result.before_ok and result.after_ok and not result.flipped and result.accepted == []


def test_a_citation_with_an_unreadable_source_fails_the_call_both_before_and_after():
    broken = record("F05", [part("가나다 라마바 사아자 차카타파하 거너더 ", None), part("정산합니다.", TRAVEL, source="kh:other:1")])

    result = rescore.rescore_record(broken)

    assert result.before_ok is False and result.after_ok is False


def test_the_summary_counts_flipped_calls_over_the_failed_ones_and_lists_every_accepted_part_once_per_call():
    summary = rescore.summarize([CLAUSE, CONCLUSION, MIXED, FINE])

    assert summary["calls"] == 4 and summary["failed_before"] == 3
    assert summary["flipped"] == 1 and summary["flipped_cases"] == ["F01"]
    assert [(row["case_id"], row["flips_call"]) for row in summary["accepted_parts"]] == [("F01", True), ("F03", False)]
    assert summary["accepted_parts"][0]["head"] == "네," and summary["accepted_parts"][0]["support"] == SALES


def test_the_summary_can_be_limited_to_follow_up_or_other_calls():
    other = record("A01", [part("가나다라 마바사아 자차카타 파하", None), part("정산합니다.", TRAVEL)], stage="effort", category="answerable")

    assert rescore.summarize([CLAUSE, other], follow_up=True)["calls"] == 1
    assert rescore.summarize([CLAUSE, other], follow_up=False)["calls"] == 1
    assert rescore.summarize([CLAUSE, other])["calls"] == 2


def test_the_command_rescores_a_recorded_file_offline_and_prints_the_counts_and_the_accepted_parts(tmp_path):
    path = tmp_path / "generation_calls.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in (CLAUSE, CONCLUSION)) + "\n", encoding="utf-8")
    out = io.StringIO()

    call_command("eval_rescore", str(path), stdout=out)

    text = out.getvalue()
    assert "실패했던 호출 2" in text and "통과로 바뀐 호출 1" in text
    assert "연 매출이 10억 원" in text and "F01" in text


def test_the_command_can_write_the_full_result_as_json(tmp_path):
    path = tmp_path / "generation_calls.jsonl"
    path.write_text(json.dumps(CLAUSE, ensure_ascii=False) + "\n", encoding="utf-8")
    target = tmp_path / "rescore.json"

    call_command("eval_rescore", str(path), "--json", str(target), stdout=io.StringIO())

    assert json.loads(target.read_text(encoding="utf-8"))["flipped"] == 1


def test_the_command_refuses_a_missing_file(tmp_path):
    with pytest.raises(CommandError, match="없"):
        call_command("eval_rescore", str(tmp_path / "nope.jsonl"), stdout=io.StringIO())


def test_a_call_with_no_citation_at_all_is_a_withhold_not_a_failed_citation_check():
    refusal = record("F06", [part("제공된 문서에서는 이 내용에 답할 수 없습니다.")], reason="NO_ALLOWED_EVIDENCE")

    summary = rescore.summarize([refusal, CLAUSE])

    assert summary["failed_before"] == 1 and summary["flipped"] == 1 and summary["recorded_failed"] == 1


def test_a_paraphrase_that_the_old_fuzzy_rule_accepted_is_not_accepted_and_the_head_is_reported_for_a_verbatim_copy():
    paraphrase = record("F09", [part("출장비 정산 기한(복귀일부터 영업일 기준 5일)을 넘기면 "), part("정산이 다음 달 급여일로 이월됩니다.", TRAVEL)])
    verbatim = record("F08", [part(" 500만 원을 넘으면 "), part("대표이사의 사전 승인이 필요합니다.", ORDER)])

    assert rescore.rescore_record(paraphrase).after_ok is False
    rows = rescore.summarize([CLAUSE, verbatim])["accepted_parts"]
    assert rows[0]["head"] == "네," and rows[1]["head"] == "" and rows[1]["support"] == ORDER  # 문단에 "없이"·"않는다"가 있어도 옮긴 글이면 받는다


def test_the_summary_counts_citations_over_several_paragraphs_because_the_record_cannot_split_them():
    several = record("F10", [part("가", TRAVEL, start=0, end=3)])

    assert rescore.summarize([several, CLAUSE])["multi_paragraph_citations"] == 1


def test_the_command_prints_the_head_and_the_matched_paragraph(tmp_path):
    path = tmp_path / "generation_calls.jsonl"
    path.write_text(json.dumps(CLAUSE, ensure_ascii=False) + "\n", encoding="utf-8")
    out = io.StringIO()

    call_command("eval_rescore", str(path), stdout=out)

    assert "머리 '네,'" in out.getvalue() and SALES in out.getvalue()
