"""인용 대조(시스템 아키텍처 4.1 ⑧, 4.2, OPEN-09·15, API 명세서 4절 "인용 대조").

모델 응답의 `search_result_location`마다 `search_result_index` -> `sent[]`의 청크, `source` = `kh:chunk:{id}`, 문단 범위, 인용 본문을 확인한다.
인용 없는 블록은 공백·구두점·목록 기호·줄바꿈이면 버리고, 공백 뺀 12자 이하에 숫자와 부정·예외 표지가 없으면 연결 글(citation_ids 빈 블록)로 남긴다(이슈 42).
같은 문장에서 인용 조각 바로 옆에 붙은 조각이 그 인용 문단의 글로 뒷받침되면 역시 citation_ids가 빈 블록으로 남긴다(이슈 49).
그 밖의 인용 없는 글이 하나라도 있거나 인용이 어긋나면 답 전체가 근거 전용이고, 응답 전체에 인용이 하나도 없거나 검증된 인용이 0개면 중립 보류다.
"""

import uuid

import pytest

from answers.providers.base import Citation, TextPart
from answers.verify import SentChunk, verify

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


# 이슈 49: 같은 문장에서 인용 조각 바로 옆에 붙은 인용 없는 조각은 그 인용 문단의 글이 뒷받침하면 받는다. 가상 코퍼스의 문단을 줄여 쓴다.
P_TRAVEL, P_SALES, P_CARD, P_ORDER, P_LEAVE = (
    "국내 출장을 마친 직원은 복귀일부터 영업일 기준 5일 이내에 출장비를 정산해야 한다. 기한을 넘기면 정산이 다음 달 급여일로 이월된다.",
    "연 매출이 10억 원 이상인 거래처는 신용 심사를 면제한다.",
    "법인카드는 1회 결제 금액이 30만 원을 넘으면 팀장의 사전 승인을 받아야 한다.",
    "발주 금액이 500만 원을 넘으면 대표이사의 사전 승인을 받아야 하며, 승인 없이 발주한 건은 대금을 지급하지 않는다.",
    "연차 휴가는 하루 단위로 신청한다.",
)
C, D = uuid.UUID(int=3), uuid.UUID(int=4)
DOC = [SentChunk(C, [P_TRAVEL, P_SALES, P_CARD]), SentChunk(D, [P_ORDER, P_LEAVE])]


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


@pytest.mark.parametrize(
    "clause, paragraph",
    [
        ("출장비 정산 기한(복귀일부터 영업일 기준 5일)을 넘기면 ", 0),  # 실제 응답: 조건절 뒤에 인용 조각이 붙는다
        ("네, 연 매출이 10억 원 이상인 거래처는 ", 1),
        ("법인카드 1회 결제 금액이 30만 원을 넘으면 ", 2),
    ],
)
def test_an_uncited_clause_before_a_cited_part_is_kept_in_place_when_the_cited_paragraph_supports_it(clause, paragraph):
    parts = [TextPart(clause), cited("그 뒤의 인용 문장입니다.", 0, paragraph)]

    assert accepted_blocks(parts) == [{"text": clause, "citation_ids": []}, {"text": "그 뒤의 인용 문장입니다.", "citation_ids": ["c1"]}]


def test_an_uncited_clause_after_a_cited_part_that_does_not_end_a_sentence_is_accepted():
    parts = [cited("기한을 넘기면 ", 0, 0), TextPart("정산이 다음 달 급여일로 이월되며")]

    assert [block["citation_ids"] for block in accepted_blocks(parts)] == [["c1"], []]


def test_accepting_a_clause_changes_no_citation_numbers_or_cited_chunks():
    parts = [cited("가", 1, 0), TextPart("법인카드 1회 결제 금액이 30만 원을 넘으면 "), cited("나", 0, 2), cited("다", 0, 1)]

    result = verify(parts, DOC)

    assert result.ok and result.cited_chunk_ids == [D, C] or result.cited_chunk_ids == [C, D]
    assert [block["citation_ids"] for block in result.blocks][1] == []


def test_an_uncited_sentence_that_ends_on_its_own_stays_a_claim_even_when_its_words_are_in_the_paragraph():
    # 같은 문단의 말뿐이어도 문장이 따로 끝나면(앞 조각이 문장을 끝냈고 이 조각도 끝낸다) 독립된 주장이다.
    claim = "발주 금액이 500만 원을 넘으면 대표이사의 사전 승인을 받아야 합니다."

    assert verify([cited("정리하면 다음과 같습니다.", 1, 0), TextPart(claim)], DOC).failure == "CITATION_CHECK_FAILED"
    assert verify([TextPart(claim), cited("정리하면 다음과 같습니다.", 1, 0)], DOC).failure == "CITATION_CHECK_FAILED"


def test_a_conclusion_sentence_with_a_number_that_is_not_in_the_paragraph_stays_a_claim():
    parts = [cited("발주 금액이 500만 원을 넘으면 대표이사의 사전 승인이 필요합니다.", 1, 0), TextPart(" 따라서 700만 원짜리 물품은 대표이사의 사전 승인을 받아야 합니다.")]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


def test_the_same_clause_with_a_different_number_fails():
    parts = [TextPart("법인카드 1회 결제 금액이 50만 원을 넘으면 "), cited("팀장 승인이 필요합니다.", 0, 2)]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


def test_a_number_that_is_only_part_of_a_longer_number_in_the_paragraph_is_a_different_number():
    # 문단에 "1"과 "30"이 있어도 "3"은 없다("30"의 앞 글자일 뿐이다). 숫자는 낱자가 아니라 이어진 덩어리로 비교한다.
    parts = [TextPart("법인카드 1회 결제 금액이 3만 원을 넘으면 "), cited("팀장 승인이 필요합니다.", 0, 2)]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


def test_thousands_separators_do_not_change_a_number():
    support = SentChunk(uuid.UUID(int=5), ["발주 금액이 1,000만 원을 넘으면 승인을 받아야 한다."])
    clause = "발주 금액이 1000만 원을 넘으면 "
    citation = Citation(f"kh:chunk:{support.chunk_id}", support.paragraphs[0], 0, 0, 1)

    assert verify([TextPart(clause), TextPart("승인을 받아야 합니다.", [citation])], [support]).ok


def test_a_clause_with_a_negation_marker_is_accepted_only_when_it_is_verbatim_in_the_paragraph():
    verbatim = "승인 없이 발주한 건은 "  # 문단에 글자 그대로 있다(공백만 다를 수 있다)
    reworded = "승인 없이 발주하면 "  # 같은 낱말이 거의 다 있지만 문단에 그대로 있지 않다
    tail = cited("대금을 지급하지 않습니다.", 1, 0)

    assert accepted_blocks([TextPart(verbatim), tail])[0] == {"text": verbatim, "citation_ids": []}
    assert verify([TextPart(reworded), tail], DOC).failure == "CITATION_CHECK_FAILED"
    # 2-gram은 90%가 문단에 있어도(뒤의 "않으며"만 다르다) 표지가 있으면 글자 그대로가 아니라서 받지 않는다.
    assert verify([TextPart("승인 없이 발주한 건은 대금을 지급하지 않으며 "), tail], DOC).failure == "CITATION_CHECK_FAILED"


def test_a_negation_marker_that_the_paragraph_does_not_state_fails_even_if_the_other_words_do():
    parts = [TextPart("연 매출이 10억 원 이상이 아닌 거래처는 "), cited("신용 심사를 면제합니다.", 0, 1)]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


def test_an_interpretation_note_stays_a_claim():
    note = "질문이 연차 휴가의 반차를 가리키는 것으로 보고 답합니다."
    tail = cited("연차 휴가는 하루 단위로 신청합니다.", 1, 1)

    assert verify([TextPart(note), tail], DOC).failure == "CITATION_CHECK_FAILED"
    assert verify([tail, TextPart(note)], DOC).failure == "CITATION_CHECK_FAILED"
    # 문장이 끝나지 않는 해석 조각도 인용 문단에 말이 없으면 받지 않는다.
    assert verify([TextPart("질문이 연차 휴가의 반차를 가리키는 것으로 보고"), tail], DOC).failure == "CITATION_CHECK_FAILED"


@pytest.mark.parametrize("ending", [".", "?", "!", "。", "\n", ".  ", "\n "])
def test_a_clause_that_ends_a_sentence_is_not_a_prefix_clause(ending):
    parts = [TextPart("법인카드 1회 결제 금액이 30만 원을 넘으면" + ending), cited("팀장 승인이 필요합니다.", 0, 2)]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


@pytest.mark.parametrize("ending", [".", "?", "!", "。", "\n", ". "])
def test_a_clause_after_a_cited_part_that_ends_a_sentence_is_not_a_suffix_clause(ending):
    parts = [cited("기한을 넘기면" + ending, 0, 0), TextPart("정산이 다음 달 급여일로 이월되며")]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


def test_a_clause_next_to_an_uncited_part_only_stays_a_claim_even_when_that_part_is_accepted_or_glue():
    clause = "법인카드 1회 결제 금액이 30만 원을 넘으면 "
    tail = cited("팀장 승인이 필요합니다.", 0, 2)

    assert verify([TextPart(clause), TextPart("그리고 "), tail], DOC).failure == "CITATION_CHECK_FAILED"
    inner = TextPart("법인카드는 1회 결제 금액이 30만 원을 넘으면 ")  # 인용 조각 바로 옆이라 받는다
    assert accepted_blocks([inner, tail])
    assert verify([TextPart(clause), inner, tail], DOC).failure == "CITATION_CHECK_FAILED"  # 안쪽 조각이 받아져도 바깥은 인용 조각과 붙어 있지 않다
    assert accepted_blocks([TextPart(clause), tail])  # 붙어 있으면 받는다(비교 기준)


def test_the_support_is_the_cited_range_of_the_neighbouring_part_not_the_rest_of_the_chunk():
    clause = TextPart("법인카드 1회 결제 금액이 30만 원을 넘으면 ")  # 문단 2(DOC[0])에 있는 글
    in_other_paragraph = cited("팀장 승인이 필요합니다.", 0, 1)  # 같은 청크지만 인용 범위가 문단 1뿐이다
    in_other_chunk = cited("연차 휴가는 신청합니다.", 1, 1)  # 다른 청크의 인용이다

    assert verify([clause, in_other_paragraph], DOC).failure == "CITATION_CHECK_FAILED"
    assert verify([clause, in_other_chunk], DOC).failure == "CITATION_CHECK_FAILED"


def test_the_support_text_comes_from_the_sent_paragraphs_not_from_the_text_the_model_supplied():
    clause = TextPart("법인카드 1회 결제 금액이 30만 원을 넘으면 ")
    # 인용 본문이 문단과 달라 대조가 막는다. 모델이 제 마음대로 지원 글을 얹을 수 없다.
    forged = Citation(f"kh:chunk:{C}", P_CARD + " 법인카드 1회 결제 금액이 30만 원을 넘으면", 0, 1, 2)

    assert verify([clause, TextPart("팀장 승인이 필요합니다.", [forged])], DOC).failure == "CITATION_CHECK_FAILED"


def test_the_support_text_joins_the_whole_cited_range_of_every_citation_of_the_neighbour():
    two_paragraphs = cited("둘 다 맞습니다.", 0, 1, 3)  # 문단 1과 2
    two_citations = TextPart("둘 다 맞습니다.", [cite_doc(0, 1), cite_doc(0, 2)])
    clause = TextPart("연 매출이 10억 원 이상인 거래처는 법인카드 1회 결제 금액이 30만 원을 넘으면 ")

    assert verify([clause, two_paragraphs], DOC).ok
    assert verify([clause, two_citations], DOC).ok


def test_a_bad_citation_still_fails_the_whole_answer_even_with_an_accepted_clause():
    bad = Citation(f"kh:chunk:{C}", "지어낸 본문", 0, 0, 1)

    assert verify([TextPart("법인카드 1회 결제 금액이 30만 원을 넘으면 "), TextPart("끝", [bad])], DOC).failure == "CITATION_CHECK_FAILED"


def test_the_clause_length_cap_counts_hangul_letters_and_digits_only():
    from answers.verify import SUPPORTED_MAX_CHARS

    base = "가나다라마바사아자차카타파하"
    long_paragraph = base * 6
    support = SentChunk(uuid.UUID(int=6), [long_paragraph])
    tail = TextPart("끝", [Citation(f"kh:chunk:{support.chunk_id}", long_paragraph, 0, 0, 1)])
    at_cap = long_paragraph[:SUPPORTED_MAX_CHARS]
    over_cap = long_paragraph[: SUPPORTED_MAX_CHARS + 1]

    assert SUPPORTED_MAX_CHARS == 60
    assert verify([TextPart(at_cap), tail], [support]).ok
    assert verify([TextPart(over_cap), tail], [support]).failure == "CITATION_CHECK_FAILED"
    assert verify([TextPart(" ,".join(at_cap) + " "), tail], [support]).ok  # 길이도 2-gram도 한글·영문·숫자만 본다(구두점·공백은 세지 않는다)
    assert verify([TextPart(" ,".join(over_cap) + " "), tail], [support]).failure == "CITATION_CHECK_FAILED"


def test_bigram_coverage_of_exactly_eighty_percent_passes_and_less_fails():
    from answers.verify import SUPPORTED_MIN_BIGRAM_COVERAGE

    paragraph = "가나다라마바사아자차카타파하"
    support = SentChunk(uuid.UUID(int=7), [paragraph])
    tail = TextPart("끝", [Citation(f"kh:chunk:{support.chunk_id}", paragraph, 0, 0, 1)])
    exactly_80 = paragraph[:13] + "거너더"  # 2-gram 15개 중 문단에 있는 것 12개
    below_80 = paragraph[:12] + "거너더너"  # 15개 중 11개

    assert SUPPORTED_MIN_BIGRAM_COVERAGE == 0.8
    assert verify([TextPart(exactly_80), tail], [support]).ok
    assert verify([TextPart(below_80), tail], [support]).failure == "CITATION_CHECK_FAILED"


def test_a_clause_with_words_that_are_not_in_the_paragraph_fails_even_without_numbers():
    parts = [TextPart("해외 출장비는 항공권 정산이 먼저 끝나야 하며 "), cited("정산이 다음 달 급여일로 이월됩니다.", 0, 0)]

    assert verify(parts, DOC).failure == "CITATION_CHECK_FAILED"


def test_a_response_whose_only_uncited_text_is_a_clause_has_no_verified_citation_when_nothing_is_cited():
    assert verify([TextPart("법인카드 1회 결제 금액이 30만 원을 넘으면 ")], DOC).failure == "NO_VERIFIED_CITATION"


# 의미가 어긋난 채 통과하는 경우(규칙이 잡지 못한다). 보증은 "그 말이 독자가 열어 볼 문단에 있다"는 출처 연결이지 참이 아니다. 알려진 한계를 시험으로 남긴다.

def test_known_limit_an_inverted_comparison_without_a_marker_passes_the_eighty_percent_bar():
    # "이상"을 "미만"으로 뒤집었다. 반대 뜻이지만 부정·예외 표지 목록에 없고 2-gram 몇 개만 어긋나며 숫자는 같다.
    support = SentChunk(uuid.UUID(int=8), ["연 매출이 10억 원 이상이면 신용 심사를 면제하고 그 밖의 거래처는 심사를 받아야 한다."])
    flipped = "연 매출이 10억 원 미만이면 신용 심사를 면제하고 "
    citation = Citation(f"kh:chunk:{support.chunk_id}", support.paragraphs[0], 0, 0, 1)

    assert verify([TextPart(flipped), TextPart("처리합니다.", [citation])], [support]).ok


def test_known_limit_a_number_moved_to_another_item_of_the_same_paragraph_passes():
    # 숫자와 낱말이 모두 문단에 있으나 "5일"이 붙는 대상이 바뀌었다. 숫자는 덩어리로만 대조하고 무엇에 붙었는지는 보지 않는다.
    support = SentChunk(uuid.UUID(int=9), ["출장비는 복귀일부터 5일 이내에 정산하고 휴가는 시작일 3일 전에 신청한다."])
    moved = "출장비는 시작일 5일 전에 정산하고 "
    citation = Citation(f"kh:chunk:{support.chunk_id}", support.paragraphs[0], 0, 0, 1)

    assert verify([TextPart(moved), TextPart("처리합니다.", [citation])], [support]).ok
