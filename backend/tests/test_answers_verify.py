"""인용 대조(시스템 아키텍처 4.1 ⑧, 4.2, OPEN-09·15, API 명세서 4절 "인용 대조").

모델 응답의 `search_result_location`마다 `search_result_index` -> `sent[]`의 청크, `source` = `kh:chunk:{id}`, 문단 범위, 인용 본문을 확인한다.
인용 없는 블록은 공백·구두점·목록 기호·줄바꿈이면 버리고, 공백 뺀 12자 이하에 숫자와 부정·예외 표지가 없으면 연결 글(citation_ids 빈 블록)로 남긴다(이슈 42).
같은 문장에서 인용 조각 바로 옆에 붙은 조각이 그 인용 문단의 글로 뒷받침되면 역시 citation_ids가 빈 블록으로 남긴다(이슈 49).
그 밖의 인용 없는 글이 하나라도 있거나 인용이 어긋나면 답 전체가 근거 전용이고, 응답 전체에 인용이 하나도 없거나 검증된 인용이 0개면 중립 보류다.
"""

import uuid

import pytest

from answers.providers.base import Citation, TextPart
from answers.verify import SentChunk, support_report, verify

A, B = uuid.UUID(int=1), uuid.UUID(int=2)
SENT = [
    SentChunk(A, ["구매 절차를 따른다.", "발주 승인은 구매팀장이 한다."]),
    SentChunk(B, ["휴가는 팀장에게 신청한다."]),
]


def cite(index, start, end, text, *, source=None):
    chunk = SENT[index] if 0 <= index < len(SENT) else None
    return Citation(source or f"kh:chunk:{chunk.chunk_id}", text, index, start, end)


def test_a_verified_citation_becomes_an_answer_block_with_a_citation_id():
    parts = [TextPart("발주 승인은 구매팀장이 합니다.", [cite(0, 1, 2, "발주 승인은 구매팀장이 한다.")])]

    result = verify(parts, SENT)

    assert result.ok and result.failure is None
    assert result.blocks == [{"text": "발주 승인은 구매팀장이 합니다.", "citation_ids": ["c1"]}]
    assert result.cited_chunk_ids == [A]


def test_citation_ids_follow_the_first_appearance_of_each_chunk_and_repeat_for_the_same_chunk():
    parts = [
        TextPart("휴가는 팀장에게 신청합니다.", [cite(1, 0, 1, "휴가는 팀장에게 신청한다.")]),
        TextPart("발주는 구매팀장이 승인합니다.", [cite(0, 1, 2, "발주 승인은 구매팀장이 한다.")]),
        TextPart("휴가 신청은 사전에 해야 합니다.", [cite(1, 0, 1, "휴가는 팀장에게 신청한다.")]),
    ]

    result = verify(parts, SENT)

    assert result.cited_chunk_ids == [B, A]
    assert [block["citation_ids"] for block in result.blocks] == [["c1"], ["c2"], ["c1"]]


def test_one_block_citing_two_chunks_lists_both_ids_in_order():
    parts = [TextPart("둘 다 맞습니다.", [cite(0, 0, 1, "구매 절차를 따른다."), cite(1, 0, 1, "휴가는 팀장에게 신청한다.")])]

    result = verify(parts, SENT)

    assert result.blocks == [{"text": "둘 다 맞습니다.", "citation_ids": ["c1", "c2"]}]


def test_a_range_over_several_paragraphs_matches_their_joined_text_whatever_the_joiner():
    for joiner in ("", "\n", " ", "\n\n"):
        text = joiner.join(["구매 절차를 따른다.", "발주 승인은 구매팀장이 한다."])

        assert verify([TextPart("답", [cite(0, 0, 2, text)])], SENT).ok


@pytest.mark.parametrize(
    "citation",
    [
        Citation("kh:chunk:00000000-0000-4000-8000-000000000009", "구매 절차를 따른다.", 0, 0, 1),  # 보낸 적 없는 출처
        Citation(f"kh:chunk:{B}", "구매 절차를 따른다.", 0, 0, 1),  # 다른 청크의 출처
        Citation("", "구매 절차를 따른다.", -1, -1, -1),  # 쓸 수 없는 종류의 인용
        Citation(f"kh:chunk:{A}", "구매 절차를 따른다.", 5, 0, 1),  # 결과 번호가 범위 밖
        Citation(f"kh:chunk:{A}", "구매 절차를 따른다.", -1, 0, 1),
        Citation(f"kh:chunk:{A}", "구매 절차를 따른다.", 0, 0, 3),  # 문단 번호가 범위 밖
        Citation(f"kh:chunk:{A}", "구매 절차를 따른다.", 0, 1, 1),  # 빈 범위
        Citation(f"kh:chunk:{A}", "구매 절차를 따른다.", 0, 2, 1),
        Citation(f"kh:chunk:{A}", "구매 절차를 따른다. (바뀜)", 0, 0, 1),  # 본문이 문단과 다르다
        Citation(f"kh:chunk:{A}", "발주 승인은 구매팀장이 한다.", 0, 0, 1),  # 다른 문단의 본문
        Citation(f"kh:chunk:{A}", "구매 절차를", 0, 0, 1),  # 문단의 일부(문단이 인용의 최소 단위다)
    ],
)
def test_any_mismatch_fails_the_whole_answer(citation):
    result = verify([TextPart("답입니다.", [citation])], SENT)

    assert not result.ok and result.failure == "CITATION_CHECK_FAILED"
    assert result.blocks == [] and result.cited_chunk_ids == []


def test_one_bad_citation_among_good_ones_fails_everything():
    parts = [
        TextPart("맞는 문장", [cite(0, 0, 1, "구매 절차를 따른다.")]),
        TextPart("틀린 문장", [Citation(f"kh:chunk:{B}", "지어낸 본문", 1, 0, 1)]),
    ]

    assert verify(parts, SENT).failure == "CITATION_CHECK_FAILED"


def test_a_claim_without_a_citation_fails_the_whole_answer():
    parts = [TextPart("맞는 문장", [cite(0, 0, 1, "구매 절차를 따른다.")]), TextPart("근거 없는 주장입니다.")]

    result = verify(parts, SENT)

    assert result.failure == "CITATION_CHECK_FAILED" and not result.ok


@pytest.mark.parametrize("filler", ["", " ", "\n\n", " . ", "- ", "* ", "• ", "1. ", "2) ", "\n- \n", "—", "(", "··· "])
def test_connectors_made_of_space_punctuation_and_list_markers_are_allowed_and_kept_as_blocks_without_citation_ids(filler):
    parts = [
        TextPart("가", [cite(0, 0, 1, "구매 절차를 따른다.")]),
        TextPart(filler),
        TextPart("나", [cite(1, 0, 1, "휴가는 팀장에게 신청한다.")]),
    ]

    result = verify(parts, SENT)

    assert result.ok
    # 모델 글을 그대로 보존한다(이슈 42 리뷰): 연결 블록은 citation_ids가 빈 채 제자리에 남고, 빈 문자열만 보탤 글이 없어 뺀다.
    kept = [block for block in result.blocks if block["text"] != "가" and block["text"] != "나"]
    assert [block["text"] for block in result.blocks] == (["가", "나"] if filler == "" else ["가", filler, "나"])
    assert all(block["citation_ids"] == [] for block in kept)
    assert result.cited_chunk_ids == [A, B]


@pytest.mark.parametrize("claim", ["1", "100원", "10. 항목 설명", "승인 한도는 1000만원", "지 않습니다.", "승인하지 않습니다", "그리고 또 승인합니다만 그것은 다릅니다"])
def test_numbers_negations_and_long_text_are_claims_not_glue(claim):
    parts = [TextPart("가", [cite(0, 0, 1, "구매 절차를 따른다.")]), TextPart(claim)]

    assert verify(parts, SENT).failure == "CITATION_CHECK_FAILED"


@pytest.mark.parametrize("glue", ["하고,", "입니다. 다만", "참고로", "그리고 승인합니다", "a", "합니다. 그리고 또한"])
def test_a_short_uncited_fragment_without_digit_or_negation_is_kept_as_glue_with_no_citation_ids(glue):
    parts = [
        TextPart("가", [cite(0, 0, 1, "구매 절차를 따른다.")]),
        TextPart(glue),
        TextPart("나", [cite(1, 0, 1, "휴가는 팀장에게 신청한다.")]),
    ]

    result = verify(parts, SENT)

    assert result.ok
    assert [block["text"] for block in result.blocks] == ["가", glue, "나"]
    assert result.blocks[1]["citation_ids"] == []
    assert result.cited_chunk_ids == [A, B]


def test_glue_length_counts_non_space_characters_and_stops_at_twelve():
    twelve = "가나다 라마바 사아자 차카타"  # 공백 빼고 12자
    thirteen = "가나다 라마바 사아자 차카타파"  # 13자
    cited = TextPart("가", [cite(0, 0, 1, "구매 절차를 따른다.")])

    assert verify([cited, TextPart(twelve)], SENT).ok
    assert verify([cited, TextPart(thirteen)], SENT).failure == "CITATION_CHECK_FAILED"


@pytest.mark.parametrize(
    "fragment",
    ["지 않습니다.", "못합니다", "없습니다", "아닙니다", "아니요", "아닌", "금지", "제외", "불가", "안 됩니다", "안됩니다", "하지 마세요"],
)
def test_a_short_fragment_with_a_negation_or_exception_marker_still_fails_the_whole_answer(fragment):
    parts = [TextPart("가", [cite(0, 0, 1, "구매 절차를 따른다.")]), TextPart(fragment)]

    assert verify(parts, SENT).failure == "CITATION_CHECK_FAILED"


def test_the_word_an_inside_another_word_is_not_a_negation_marker():
    parts = [TextPart("가", [cite(0, 0, 1, "구매 절차를 따른다.")]), TextPart("안내합니다")]

    assert verify(parts, SENT).ok


def test_a_response_with_no_citation_at_all_is_no_verified_citation_even_if_it_has_a_claim():
    refusal = TextPart("제공된 문서에서는 이 내용에 답할 수 없습니다.")

    result = verify([refusal], SENT)

    assert not result.ok and result.failure == "NO_VERIFIED_CITATION"
    assert verify([TextPart("하고,"), refusal], SENT).failure == "NO_VERIFIED_CITATION"


def test_connectors_only_means_no_verified_citation_so_the_answer_is_withheld():
    result = verify([TextPart("\n\n"), TextPart(" - ")], SENT)

    assert not result.ok and result.failure == "NO_VERIFIED_CITATION"


def test_no_parts_means_no_verified_citation():
    assert verify([], SENT).failure == "NO_VERIFIED_CITATION"


# 이슈 49: 같은 문장에서 인용 조각 바로 옆에 붙은 인용 없는 조각은 그 인용 문단에서 글자 그대로 옮긴 글일 때만 받는다(2026-12-14 사용자가 인용 없는 조각 실패를 고치라고 결정했고, 글자 그대로 한정은 메인 세션이 두 차례 리뷰 뒤에 골랐다). 바꿔 쓴 글은 받지 않는다.
# 가상 코퍼스의 문단을 줄여 쓴다.
P_TRAVEL, P_SALES, P_CARD, P_ORDER, P_LEAVE = (
    "국내 출장을 마친 직원은 복귀일부터 영업일 기준 5일 이내에 출장비를 정산해야 한다. 기한을 넘기면 정산이 다음 달 급여일로 이월된다.",
    "연 매출이 10억 원 이상인 거래처는 신용 심사를 면제한다.",
    "법인카드는 1회 결제 금액이 30만 원을 넘으면 팀장의 사전 승인을 받아야 한다.",
    "발주 금액이 500만 원을 넘으면 대표이사의 사전 승인을 받아야 하며, 승인 없이 발주한 건은 대금을 지급하지 않는다.",
    "연차 휴가는 하루 단위로 신청한다.",
)
C, D = uuid.UUID(int=3), uuid.UUID(int=4)
DOC = [SentChunk(C, [P_TRAVEL, P_SALES, P_CARD]), SentChunk(D, [P_ORDER, P_LEAVE])]
CARD_CLAUSE = "법인카드는 1회 결제 금액이 30만 원을 넘으면 "  # P_CARD에서 글자 그대로 옮긴 조건절(연결 글이 아닌 길이)


def cite_doc(index, start, end=None):
    end = start + 1 if end is None else end
    chunk = DOC[index]
    return Citation(f"kh:chunk:{chunk.chunk_id}", "".join(chunk.paragraphs[start:end]), index, start, end)


def cited(text, index, start, end=None):
    return TextPart(text, [cite_doc(index, start, end)])


def accepted_blocks(parts, sent=DOC):
    result = verify(parts, sent)
    assert result.ok, result.failure
    return result.blocks


def supported(paragraph, clause):
    """조각 하나가 문단 하나에서 글자 그대로 옮긴 글인가(연결 글 판정과 인접 규칙은 보지 않는다)."""
    return support_report(clause, [paragraph]).ok


# 규칙 하나하나: 토큰 단위로 글자 그대로

@pytest.mark.parametrize(
    "clause, paragraph",
    [
        ("네, 연 매출이 10억 원 이상인 거래처는 ", 1),  # 실제 응답: 예·네 머리는 뗀다
        (CARD_CLAUSE, 2),
        ("기한을 넘기면 정산이 다음 달 급여일로 이월된다", 0),  # 문단 안 둘째 문장(끝 구두점은 무시)
    ],
)
def test_an_uncited_clause_before_a_cited_part_is_kept_in_place_when_it_is_copied_verbatim_from_the_cited_paragraph(clause, paragraph):
    parts = [TextPart(clause), cited("그 뒤의 인용 문장입니다.", 0, paragraph)]

    assert accepted_blocks(parts) == [{"text": clause, "citation_ids": []}, {"text": "그 뒤의 인용 문장입니다.", "citation_ids": ["c1"]}]


def test_an_uncited_clause_after_a_cited_part_that_does_not_end_a_sentence_is_accepted():
    parts = [cited("기한을 넘기면 ", 0, 0), TextPart("정산이 다음 달 급여일로 이월된다")]

    assert [block["citation_ids"] for block in accepted_blocks(parts)] == [["c1"], []]


def test_accepting_a_clause_changes_no_citation_numbers_or_cited_chunks():
    parts = [cited("가", 1, 0), TextPart(CARD_CLAUSE), cited("나", 0, 2), cited("다", 0, 1)]

    result = verify(parts, DOC)

    assert result.ok and result.cited_chunk_ids == [D, C]
    assert [block["citation_ids"] for block in result.blocks] == [["c1"], [], ["c2"], ["c2"]]


def test_a_paraphrase_of_the_cited_paragraph_is_no_longer_accepted():
    # 이슈 49 첫 구현은 낱말 2-gram 80%로 받았다. 같은 낱말이라도 바꿔 쓴 글(괄호로 묶고 순서를 바꿈)은 이제 받지 않는다.
    paraphrase = "출장비 정산 기한(복귀일부터 영업일 기준 5일)을 넘기면 "

    assert verify([TextPart(paraphrase), cited("정산이 다음 달 급여일로 이월됩니다.", 0, 0)], DOC).failure == "CITATION_CHECK_FAILED"


def test_the_answer_particles_ne_and_ye_are_the_only_heads_that_are_dropped():
    paragraph = "연 매출이 10억 원 이상인 거래처는 최근 1년 이내에 발급된 신용평가서를 추가로 제출한다."
    clause = "연 매출이 10억 원 이상인 거래처는"

    assert supported(paragraph, "네, " + clause) and supported(paragraph, "예, " + clause) and supported(paragraph, " 네 ,  " + clause)
    assert not supported(paragraph, "아니요, " + clause)  # 머리에 다른 말이 오면 지우지 않아 글자가 다르다
    assert not supported(paragraph, "작년까지는, " + clause)  # 일반 연결 글 머리는 떼지 않는다
    assert not supported(paragraph, "네,")  # 머리만 있으면 남는 글이 없다
    assert not supported(paragraph, " , ")


@pytest.mark.parametrize(
    "paragraph, clause",
    [
        ("직원 연차 휴가의 이월은 허용되지 않는다.", "직원 연차 휴가의 이월은 허용된다"),  # 문단의 부정이 조각에서 빠졌다
        ("환불 수수료는 3만 원이다.", "환불 수수료는 3억 원이다"),
        ("환불 수수료는 삼만 원이다.", "환불 수수료는 오만 원이다"),
        ("보증금은 30만 원이다.", "보증금은 ９９만 원이다"),
        ("기본 수수료는 3.5%이고 최대 5회, 3일 이내.", "기본 수수료는 5.3%이고 최대 5회 3일"),
        ("연 매출이 10억 원 이상인 거래처는 신용평가서를 추가로 제출한다.", "연 매출이 10억 원 미만인 거래처는"),
        ("발주 금액이 50만 원 이상 500만 원 이하이면 구매팀장이 승인한다.", "발주 금액이 50만 원 이상 5000만 원 이하이면"),
        ("연 매출이 10억 원 이상인 거래처는 신용평가서를 추가로 제출한다.", "연 매출이 10억 원 이하인 거래처는"),
        # 리뷰 2회차: 낱말 유사도로는 정직한 바꿔 쓰기와 구분되지 않아 글자 그대로만 받는다.
        ("개인 카드로 결제하지 말고 법인 카드로 결제한다.", "개인 카드로 결제한다"),
        ("미승인 건은 반려한다.", "승인 건은 반려한다"),
        ("부적격 업체는 입찰에서 배제한다.", "적격 업체는 입찰에서 배제한다"),
        ("금액 > 100만 원이면 이사 승인이 필요하다.", "금액 < 100만 원이면"),
        ("증감률은 -5%이다.", "증감률은 +5%이다"),
        ("Refunds are not allowed after 30 days.", "Refunds are allowed after 30 days"),
        ("No refunds after 30 days.", "refunds after 30 days"),
        ("구매팀이 승인하고 재무팀이 지급한다.", "재무팀이 승인하고 구매팀이 지급한다"),
        ("환불 수수료는 三萬 원이다.", "환불 수수료는 五萬 원이다"),
        ("법인 카드로 결제한다.", "작년까지는, 법인 카드로 결제한다"),
        ("연 매출이 10억 원 이상인 거래처는 신용평가서를 추가로 제출한다.", "아니요, 연 매출이 10억 원 이상인 거래처는"),
    ],
)
def test_review_inputs_that_changed_the_meaning_are_rejected(paragraph, clause):
    assert not supported(paragraph, clause)


def test_a_clause_that_starts_inside_a_paragraph_token_is_not_a_match():
    assert not supported("미승인 건은 반려한다.", "승인 건은 반려한다")
    assert supported("승인 건은 반려한다.", "승인 건은 반려한다")  # 비교 기준


def test_a_clause_that_ends_inside_a_paragraph_token_is_not_a_match():
    assert not supported("개인 카드로 결제하지 말고 법인 카드로 결제한다.", "법인 카드로 결제")
    assert supported("개인 카드로 결제하지 말고 법인 카드로 결제한다.", "법인 카드로 결제한다")


def test_a_clause_may_not_span_two_paragraphs_of_the_cited_range():
    first, second = "정산 기한은 5일이다.", "기한을 넘기면 이월한다."
    assert support_report("5일이다. 기한을 넘기면", [first, second]).ok is False
    assert support_report("정산 기한은 5일이다. 기한을 넘기면", [first, second]).ok is False
    assert support_report("기한을 넘기면 이월한다", [first, second]).paragraph_index == 1  # 각 문단이 따로 후보다


def test_a_clause_is_checked_against_each_cited_paragraph_separately_and_reports_the_one_that_matched():
    first, second = P_SALES, P_CARD

    report = support_report(CARD_CLAUSE, [first, second])

    assert report.ok and report.paragraph == second and report.paragraph_index == 1 and report.reason == ""
    assert support_report("네, 연 매출이 10억 원 이상인 거래처는", [first, second]).head == "네,"


def test_a_negator_token_right_before_the_run_rejects_it():
    assert not supported("개인 카드로 안 결제한다.", "결제한다")
    assert not supported("개인 카드로 못 결제한다.", "결제한다")
    assert not supported("Refunds are not allowed.", "allowed")
    assert not supported("Never allowed.", "allowed")
    assert not supported("It isn't allowed.", "allowed")
    assert not supported("It isn’t allowed.", "allowed")
    assert not supported("He cannot refund.", "refund")
    assert not supported("Refunds without approval are void.", "approval are void")
    assert not supported("Everything except weekends is open.", "weekends is open")
    assert not supported("NOT allowed.", "allowed")  # 대소문자를 가리지 않는다
    assert not supported('"Not" allowed.', "allowed")  # 가장자리 구두점은 벗기고 비교한다
    assert supported("It is allowed.", "allowed")
    assert supported("Staff want a client count.", "a client count")  # "want"·"client"는 n't 꼴이 아니다
    assert supported("Staff want a client count.", "client count")


def test_the_same_words_in_a_different_paragraph_than_the_adjacent_citation_are_not_support():
    in_other_paragraph = cited("팀장 승인이 필요합니다.", 0, 1)  # 인용 범위가 문단 1(P_SALES)뿐이다
    in_other_chunk = cited("연차 휴가는 신청합니다.", 1, 1)

    assert verify([TextPart(CARD_CLAUSE), in_other_paragraph], DOC).failure == "CITATION_CHECK_FAILED"
    assert verify([TextPart(CARD_CLAUSE), in_other_chunk], DOC).failure == "CITATION_CHECK_FAILED"


def test_the_support_comes_from_the_sent_paragraphs_not_from_the_text_the_model_supplied():
    # 인용 본문이 문단과 다르면 대조가 막는다. 모델이 제 마음대로 지원 글을 얹을 수 없다.
    forged = Citation(f"kh:chunk:{C}", P_CARD + " " + CARD_CLAUSE, 0, 1, 2)

    assert verify([TextPart(CARD_CLAUSE), TextPart("팀장 승인이 필요합니다.", [forged])], DOC).failure == "CITATION_CHECK_FAILED"


def test_every_paragraph_of_a_range_and_every_citation_of_the_neighbour_is_a_separate_candidate():
    two_paragraphs = cited("둘 다 맞습니다.", 0, 1, 3)  # 문단 1과 2
    two_citations = TextPart("둘 다 맞습니다.", [cite_doc(0, 1), cite_doc(0, 2)])

    for neighbour in (two_paragraphs, two_citations):
        assert verify([TextPart("네, 연 매출이 10억 원 이상인 거래처는 "), neighbour], DOC).ok
        assert verify([TextPart(CARD_CLAUSE), neighbour], DOC).ok
        # 두 문단에 걸친 글은 어느 문단 하나에도 통째로 들어 있지 않다.
        assert verify([TextPart("연 매출이 10억 원 이상인 거래처는 신용 심사를 면제한다. 법인카드는 1회 결제 금액이 30만 원을 넘으면 "), neighbour], DOC).failure == "CITATION_CHECK_FAILED"


def test_a_bad_citation_still_fails_the_whole_answer_even_with_an_accepted_clause():
    bad = Citation(f"kh:chunk:{C}", "지어낸 본문", 0, 0, 1)

    assert verify([TextPart(CARD_CLAUSE), TextPart("끝", [bad])], DOC).failure == "CITATION_CHECK_FAILED"


def test_there_is_no_length_cap_on_a_verbatim_copy():
    long_paragraph = " ".join(["가나다라마바사아자차카타파하"] * 12)  # 한 문단이 100자를 넘는다
    support = SentChunk(uuid.UUID(int=6), [long_paragraph])
    tail = TextPart("끝", [Citation(f"kh:chunk:{support.chunk_id}", long_paragraph, 0, 0, 1)])

    assert verify([TextPart(long_paragraph[:-1]), tail], [support]).failure == "CITATION_CHECK_FAILED"  # 끝 글자를 뺀 마지막 토큰은 글자 그대로가 아니다
    assert verify([TextPart(long_paragraph), tail], [support]).ok


def test_edge_punctuation_is_the_only_difference_that_is_ignored():
    paragraph = '(복귀일부터 5일) "정산해야 한다," 라고 한다.'

    assert supported(paragraph, "복귀일부터 5일) 정산해야")  is False  # 가운데 토큰의 구두점은 글자다
    assert supported(paragraph, "복귀일부터 5일")  # 첫 토큰의 여는 괄호는 무시한다
    assert supported(paragraph, "(복귀일부터 5일)")  # 조각이 그대로 옮겼으면 그것도 같다
    assert supported(paragraph, "5일)")  # 끝 토큰의 닫는 괄호와 마침표는 무시한다
    assert supported(paragraph, "5일")
    assert supported(paragraph, '라고 한다')  # 끝 토큰의 마침표
    assert supported(paragraph, '라고 한다.')  # 조각 끝 토큰의 구두점
    assert not supported("금액 <100만 원이면", "100만 원이면")  # 비교 기호는 여는 괄호가 아니다


def test_full_width_digits_and_letters_are_not_read_as_ordinary_ones():
    # 호환 정규화(NFKC)를 쓰지 않는다: 화면에서 다르게 보이는 글이 같은 글로 접히지 않는다.
    assert supported("보증금은 30만 원이다.", "보증금은 30만 원이다")
    assert not supported("보증금은 30만 원이다.", "보증금은 ３０만 원이다")
    assert not supported("보증금은 ３０만 원이다.", "보증금은 30만 원이다")


def test_the_same_number_written_differently_is_not_a_copy():
    assert not supported("보증금 1,000만 원은 환불한다.", "보증금 1000만 원은")
    assert supported("기준은 3.5회이다.", "기준은 3.5회이다")
    assert not supported("기준은 3.5회이다.", "기준은 5회이다")


def test_a_character_added_inside_a_token_is_not_a_copy():
    paragraph = "가나다라마바사아자차카타파하"

    assert supported(paragraph, paragraph)
    assert not supported(paragraph, paragraph[:6] + "거" + paragraph[6:])


def test_a_korean_numeral_amount_is_copied_or_rejected_like_any_other_text():
    assert supported("환불 수수료는 삼만 원이다.", "환불 수수료는 삼만 원이다")
    paragraph = "환불 수수료는 삼천 원이고 오만 원은 보증금이다."
    assert supported(paragraph, "환불 수수료는 삼천 원이고")
    assert not supported(paragraph, "환불 수수료는 삼만 원이고")


def test_a_short_claim_with_a_korean_numeral_amount_is_not_glue():
    # 아라비아 숫자가 없어도 한글 숫자 금액은 연결 글이 아니다(12자 이하라도 주장이다).
    assert verify([TextPart("가", [cite(0, 0, 1, "구매 절차를 따른다.")]), TextPart("오만 원입니다")], SENT).failure == "CITATION_CHECK_FAILED"


# 문장 경계(리뷰 1회차 G: 그대로다)

@pytest.mark.parametrize("ending", [".", "?", "!", "。", "\n", ".  ", "\n "])
def test_a_clause_that_ends_a_sentence_is_not_a_prefix_clause(ending):
    assert accepted_blocks([TextPart(CARD_CLAUSE.rstrip()), cited("팀장 승인이 필요합니다.", 0, 2)])  # 비교 기준
    parts = [TextPart(CARD_CLAUSE.rstrip() + ending), cited("팀장 승인이 필요합니다.", 0, 2)]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


@pytest.mark.parametrize("ending", [".", "?", "!", "。", "\n", ". "])
def test_a_clause_after_a_cited_part_that_ends_a_sentence_is_not_a_suffix_clause(ending):
    parts = [cited("기한을 넘기면" + ending, 0, 0), TextPart("정산이 다음 달 급여일로 이월된다")]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


@pytest.mark.parametrize("lead_ending", ["다.)", '다."', "다.”", "다.」", "다.'", "다.] ", "다?)"])
def test_a_cited_part_that_ends_in_closing_marks_after_the_full_stop_ends_the_sentence(lead_ending):
    head = cited("팀장 승인이 필요합" + lead_ending, 0, 0)

    assert not verify([head, TextPart("정산이 다음 달 급여일로 이월된다")], DOC).ok
    assert verify([cited("팀장 승인이 필요합", 0, 0), TextPart("정산이 다음 달 급여일로 이월된다")], DOC).ok  # 비교 기준(앞 조각이 안 끝남)


def test_a_full_width_full_stop_ends_the_sentence_too():
    head = cited("팀장 승인이 필요합니다．", 0, 0)

    assert not verify([head, TextPart("정산이 다음 달 급여일로 이월된다")], DOC).ok


def test_an_uncited_part_that_starts_with_sentence_ending_punctuation_is_not_the_cited_sentence():
    clause = "정산이 다음 달 급여일로 이월된다"
    head = cited("기한을 넘기면 ", 0, 0)

    assert verify([head, TextPart(" " + clause)], DOC).ok  # 비교 기준: 이어지는 문장이면 받는다
    for start in (". ", "。", "\n", "? ", "! "):
        assert not verify([head, TextPart(start + clause)], DOC).ok


def test_a_clause_ending_in_closing_marks_after_a_full_stop_is_a_finished_sentence():
    tail = cited("팀장 승인이 필요합니다.", 0, 2)

    assert not verify([TextPart(CARD_CLAUSE.rstrip() + '."'), tail], DOC).ok
    assert not verify([TextPart(CARD_CLAUSE.rstrip() + ".)"), tail], DOC).ok


# 인접

def test_an_uncited_sentence_that_ends_on_its_own_stays_a_claim_even_when_its_words_are_in_the_paragraph():
    # 같은 문단의 글을 그대로 옮겨도 문장이 따로 끝나면(앞 조각이 문장을 끝냈고 이 조각도 끝낸다) 독립된 주장이다.
    claim = "법인카드는 1회 결제 금액이 30만 원을 넘으면 팀장의 사전 승인을 받아야 한다."

    assert verify([cited("정리하면 다음과 같습니다.", 0, 2), TextPart(claim)], DOC).failure == "CITATION_CHECK_FAILED"
    assert verify([TextPart(claim), cited("정리하면 다음과 같습니다.", 0, 2)], DOC).failure == "CITATION_CHECK_FAILED"


def test_a_conclusion_sentence_with_a_number_that_is_not_in_the_paragraph_stays_a_claim():
    parts = [cited("발주 금액이 500만 원을 넘으면 대표이사의 사전 승인이 필요합니다.", 1, 0), TextPart(" 따라서 700만 원짜리 물품은 대표이사의 사전 승인을 받아야 합니다.")]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


def test_the_same_clause_with_a_different_number_fails():
    parts = [TextPart("법인카드는 1회 결제 금액이 50만 원을 넘으면 "), cited("팀장 승인이 필요합니다.", 0, 2)]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


def test_a_clause_with_a_negation_marker_is_accepted_only_when_it_is_copied_verbatim():
    verbatim = "승인 없이 발주한 건은 "
    reworded = "승인 없이 발주하면 "
    tail = cited("대금을 지급하지 않습니다.", 1, 0)

    assert accepted_blocks([TextPart(verbatim), tail])[0] == {"text": verbatim, "citation_ids": []}
    assert verify([TextPart(reworded), tail], DOC).failure == "CITATION_CHECK_FAILED"
    assert verify([TextPart("승인 없이 발주한 건은 대금을 지급하지 않으며 "), tail], DOC).failure == "CITATION_CHECK_FAILED"
    assert verify([TextPart(" 500만 원을 넘으면 "), tail], DOC).ok  # 문단에 "없이"가 있어도 옮긴 글이면 받는다


def test_a_negation_marker_that_the_paragraph_does_not_state_fails():
    parts = [TextPart("연 매출이 10억 원 이상이 아닌 거래처는 "), cited("신용 심사를 면제합니다.", 0, 1)]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


def test_an_interpretation_note_stays_a_claim():
    note = "질문이 연차 휴가의 반차를 가리키는 것으로 보고 답합니다."
    tail = cited("연차 휴가는 하루 단위로 신청합니다.", 1, 1)

    assert verify([TextPart(note), tail], DOC).failure == "CITATION_CHECK_FAILED"
    assert verify([tail, TextPart(note)], DOC).failure == "CITATION_CHECK_FAILED"
    assert verify([TextPart("질문이 연차 휴가의 반차를 가리키는 것으로 보고"), tail], DOC).failure == "CITATION_CHECK_FAILED"


def test_a_clause_next_to_an_uncited_part_only_stays_a_claim_even_when_that_part_is_accepted_or_glue():
    tail = cited("팀장 승인이 필요합니다.", 0, 2)
    inner = TextPart("법인카드는 1회 결제 금액이 30만 원을 넘으면 ")  # 인용 조각 바로 옆이라 받는다
    outer = TextPart("법인카드는 1회 결제 금액이 30만 원을 넘으면 팀장의 사전 승인을 받아야 한다 ")

    assert verify([TextPart(CARD_CLAUSE), TextPart("그리고 "), tail], DOC).failure == "CITATION_CHECK_FAILED"
    assert accepted_blocks([inner, tail])
    assert verify([outer, inner, tail], DOC).failure == "CITATION_CHECK_FAILED"  # 안쪽 조각이 받아져도 바깥은 인용 조각과 붙어 있지 않다


def test_a_response_whose_only_uncited_text_is_a_clause_has_no_verified_citation_when_nothing_is_cited():
    assert verify([TextPart(CARD_CLAUSE)], DOC).failure == "NO_VERIFIED_CITATION"


# 남은 알려진 한계(규칙이 잡지 못한다). 보증은 "그 말이 독자가 열어 볼 문단에 있다"는 출처 연결이지 참이 아니다.

def test_known_limit_a_verbatim_clause_may_be_followed_by_a_cited_part_whose_own_wording_differs_from_the_passage():
    # 인용 조각 자신의 글은 지금도 인용 문단과 대조하지 않는다(이슈 49 이전부터). 옮긴 조건절 뒤에 엉뚱한 결론이 붙어도 대조는 통과한다.
    parts = [TextPart(CARD_CLAUSE), cited("대표이사의 승인이 필요하지 않습니다.", 0, 2)]

    assert verify(parts, DOC).ok


def test_known_limit_a_run_that_stops_right_before_the_paragraphs_negation_is_still_a_copy():
    # 토큰 앞의 부정어는 보지만 뒤의 부정어("않는다")는 보지 않는다. 앞쪽 조건절이 문단의 끝 서술을 떼어 낸 경우다.
    assert supported("법인 카드로 결제하지 않는다.", "법인 카드로 결제하지")


def test_known_limit_a_short_claim_passes_as_glue_before_any_support_check():
    # #42의 연결 글 규칙(공백 뺀 12자 이하, 숫자·부정 표지 없음)이 먼저 적용된다. 문단에 없는 짧은 주장도 이 규칙으로 통과한다.
    parts = [cited("가", 0, 0), TextPart("개인 카드로 결제한다")]

    assert verify(parts, DOC).ok


def test_only_canonical_normalisation_is_applied_to_both_sides():
    # 자모로 풀어 쓴 한글(NFD)은 같은 글자로 본다(정준 정규화).
    import unicodedata

    assert supported("법인 카드로 결제한다.", unicodedata.normalize("NFD", "법인 카드로 결제한다"))
    assert supported(unicodedata.normalize("NFD", "법인 카드로 결제한다."), "법인 카드로 결제한다")
    assert not supported("법인 카드로. 결제한다", "법인 카드로 결제한다")
    assert not supported("법인 카드로 결제한다", "법인 카드로. 결제한다")  # 가운데 구두점은 글자다


def test_the_answer_particle_head_needs_its_comma():
    paragraph = "연 매출이 10억 원 이상인 거래처는 추가 서류를 낸다."

    assert not supported(paragraph, "네 연 매출이 10억 원 이상인 거래처는")  # 쉼표 없는 "네"는 머리가 아니라 첫 토큰이다


# 이슈 49 리뷰 3회차: 눈에 다르게 보이는 글, 부정어 가리기, 문장 경계 가리기, 끝 구두점, 속도

def _suffix_after(paragraph, lead, clause):
    """문단을 인용한 앞 조각(`lead`, 끝나지 않은 글) 바로 뒤에 붙은 인용 없는 조각이 받아들여지는가."""
    chunk = SentChunk(uuid.UUID(int=200), [paragraph])
    head = TextPart(lead, [Citation(f"kh:chunk:{chunk.chunk_id}", paragraph, 0, 0, 1)])
    return verify([head, TextPart(clause)], [chunk]).ok


@pytest.mark.parametrize(
    "paragraph, clause",
    [
        ("법인카드 1회 결제 한도는 105원이다.", " 한도는 10⁵원이다."),  # 위첨자 5
        ("비율은 1/2이다.", "비율은 ½이다"),
        ("비율은 1⁄2이다.", "비율은 ½이다"),
        ("1단계에서 승인한다.", "①단계에서 승인한다"),
        ("코드는 103이다.", "코드는 10³이다"),
        ("보증금은 30만 원이다.", "보증금은 ３０만 원이다"),  # 전각 숫자
        ("Refunds are allowed.", "Ｒefunds are allowed"),  # 전각 영문
    ],
)
def test_text_that_only_looks_alike_after_compatibility_folding_is_not_a_copy(paragraph, clause):
    assert not supported(paragraph, clause)


def test_the_look_alike_clause_is_rejected_as_a_suffix_clause_too():
    paragraph = "법인카드 1회 결제 한도는 105원이다."

    assert _suffix_after(paragraph, "법인카드 1회 결제", " 한도는 105원이다.")  # 비교 기준: 글자가 같으면 받는다
    assert not _suffix_after(paragraph, "법인카드 1회 결제", " 한도는 10⁵원이다.")


@pytest.mark.parametrize(
    "paragraph, clause",
    [
        ("Refunds are **not** issued for orders over 100 dollars.", " issued for orders over 100 dollars."),
        ("Refunds are _not_ issued for orders over 100 dollars.", "issued for orders over 100 dollars."),
        ("Refunds are ~~not~~ issued for orders over 100 dollars.", "issued for orders over 100 dollars."),
        ("Refunds are `not` issued for orders over 100 dollars.", "issued for orders over 100 dollars."),
        ("Refunds are not​ issued for orders over 100 dollars.", "issued for orders over 100 dollars."),
        ("Refunds are not— issued for orders over 100 dollars.", "issued for orders over 100 dollars."),
        ("Refunds are not… issued for orders over 100 dollars.", "issued for orders over 100 dollars."),
        ("Refunds are n*ot issued for orders over 100 dollars.", "issued for orders over 100 dollars."),
        ("개인 카드는 _못_ 결제한다.", "결제한다"),
        ("개인 카드는 **안** 결제한다.", "결제한다"),
        ("It isn't allowed.", "allowed"),
        ("It isn’t allowed.", "allowed"),
        ("It isn't** allowed.", "allowed"),
    ],
)
def test_a_negator_hidden_by_symbols_or_invisible_characters_still_rejects_the_run(paragraph, clause):
    assert not supported(paragraph, clause)


@pytest.mark.parametrize(
    "paragraph, clause",
    [
        ("Employees may not, under any circumstances, claim more than 100 dollars per day.", " claim more than 100 dollars per day."),
        ("No single employee may claim more than 100 dollars per day.", "employee may claim more than 100 dollars per day."),
        ("Unless approved, staff may claim 100 dollars.", "staff may claim 100 dollars."),
        ("개인 카드로는 안 되고 법인 카드로 결제한다.", "법인 카드로 결제한다"),
        ("개인 카드로는 못 쓰고 법인 카드로 결제한다.", "법인 카드로 결제한다"),
        ("It is not. Allowed after 30 days.", "Allowed after 30 days"),  # 바로 앞 토큰은 문장이 끝나도 본다
        ("해당 없음 안. 결제한다.", "결제한다"),
    ],
)
def test_a_negator_earlier_in_the_same_sentence_rejects_the_run(paragraph, clause):
    assert not supported(paragraph, clause)


@pytest.mark.parametrize("negator", ["nor", "neither", "nobody", "nothing", "none", "unless", "hardly", "rarely", "seldom", "barely", "Never", "NON", "cannot", "no"])
def test_every_listed_negator_rejects_a_run_later_in_its_sentence(negator):
    assert not supported(f"Staff {negator} often may claim 100 dollars.", "may claim 100 dollars.")
    assert supported("Staff often may claim 100 dollars.", "may claim 100 dollars.")  # 비교 기준


def test_a_negator_in_a_previous_sentence_or_line_does_not_reject_the_run():
    assert supported("Refunds are not issued. Orders over 100 dollars qualify.", "Orders over 100 dollars qualify.")
    assert supported("Refunds are not issued\nOrders over 100 dollars qualify", "Orders over 100 dollars qualify")  # 줄바꿈도 문장 경계다
    assert supported("개인 카드로는 안 된다. 법인 카드로 결제한다.", "법인 카드로 결제한다")
    assert supported("**Refunds are not issued.** Orders over 100 dollars qualify.", "Orders over 100 dollars qualify.")
    assert supported(P_ORDER, " 500만 원을 넘으면 ")  # 부정은 열 뒤에 있다
    assert supported("Refunds are not issued... Orders over 100 dollars qualify.", "Orders over 100 dollars qualify.")  # 말줄임표도 문장 끝이다


@pytest.mark.parametrize("ending", [".​", ".**", "**.**", ".​**", "_._", "~~.~~", ".`", "…", "...", ".”​", ". ​"])
def test_a_cited_part_whose_end_is_hidden_behind_emphasis_or_invisible_marks_still_ends_the_sentence(ending):
    paragraph = "법인카드 한도는 50만원이다. 초과 시 팀장 승인이 반드시 필요하다."

    assert _suffix_after(paragraph, "법인카드 한도는 50만원이다", "초과 시 팀장 승인이 반드시 필요하다")  # 비교 기준: 끝나지 않은 앞 조각
    assert not _suffix_after(paragraph, "법인카드 한도는 50만원이다" + ending, "초과 시 팀장 승인이 반드시 필요하다")


@pytest.mark.parametrize("start", ["​. ", "**. ", "…", "​\n", "…​"])
def test_an_uncited_part_that_starts_with_hidden_sentence_break_marks_is_a_new_sentence(start):
    paragraph = "법인카드 한도는 50만원이다. 초과 시 팀장 승인이 반드시 필요하다."

    assert not _suffix_after(paragraph, "법인카드 한도는 50만원이다", start + "초과 시 팀장 승인이 반드시 필요하다")


def test_an_ellipsis_ends_a_prefix_clause_too():
    assert not verify([TextPart(CARD_CLAUSE.rstrip() + "…"), cited("팀장 승인이 필요합니다.", 0, 2)], DOC).ok
    assert not verify([TextPart(CARD_CLAUSE.rstrip() + "​."), cited("팀장 승인이 필요합니다.", 0, 2)], DOC).ok
    assert not verify([TextPart(CARD_CLAUSE.rstrip() + ".**"), cited("팀장 승인이 필요합니다.", 0, 2)], DOC).ok


def test_only_a_trailing_comma_is_ignored_at_the_end_of_the_clause():
    assert not supported("The order was approved.", "The order was approved?")
    assert not supported("The order was approved.", "The order was approved!")
    assert not supported("The order was approved.", "The order was approved;")
    assert supported("그는 승인하며 지급한다.", "그는 승인하며,")  # 쉼표
    assert supported("그는 승인하며, 지급한다.", "그는 승인하며")  # 문단 쪽 쉼표
    assert supported("건을 승인한다.", "건을 승인한다")  # 문단 쪽 마침표
    assert supported("건을 승인한다.", "건을 승인한다.")  # 같은 글자
    assert not supported("건을 승인한다", "건을 승인한다.")  # 조각에만 있는 마침표는 글자가 다르다
    assert supported("건을 승인한다.", "건을 승인한다 , ")  # 쉼표와 공백


def test_a_large_paragraph_and_a_long_clause_are_matched_in_well_under_a_second():
    import time

    tokens = [f"w{index}" for index in range(20_000)]
    paragraph = " ".join(tokens)
    clause = " ".join(tokens[7_000:8_000])
    started = time.perf_counter()

    report = support_report(clause, [paragraph])
    repeated = support_report(" ".join(["가"] * 999 + ["나"]), [" ".join(["가"] * 20_000)])

    assert report.ok and report.paragraph_index == 0
    assert not repeated.ok
    assert time.perf_counter() - started < 1.0


def test_the_sentence_boundary_helpers_look_through_emphasis_invisible_marks_and_closers():
    from answers.verify import ends_sentence, starts_with_sentence_break

    for text in ("끝이다.", "끝이다.**", "**끝이다.**", "_끝이다._", "끝이다.​", "끝이다.​**", '끝이다."', "끝이다.)", "끝이다…", "끝이다...", "끝이다．", "끝이다？", "끝이다\n", "끝이다。"):
        assert ends_sentence(text), text
    for text in ("끝이다", "끝이다,", "끝이다**", "끝이다​", "끝이다 ", "끝이다．5"):
        assert not ends_sentence(text), text
    for text in (". 다음", "​. 다음", "**. 다음", "…다음", "\n다음", "。다음", "？다음"):
        assert starts_with_sentence_break(text), text
    for text in ("다음", " 다음", "​다음", "**다음", ", 다음"):
        assert not starts_with_sentence_break(text), text


def test_a_negator_with_an_invisible_character_inside_a_contraction_still_rejects_the_run():
    assert not supported("It isn'​t allowed.", "allowed")
    assert not supported("It is​n't allowed.", "allowed")
