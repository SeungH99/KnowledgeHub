"""인용 대조(시스템 아키텍처 4.1 ⑧, 4.2, OPEN-09·15, API 명세서 4절 "인용 대조").

모델 응답의 `search_result_location`마다 `search_result_index` -> `sent[]`의 청크, `source` = `kh:chunk:{id}`, 문단 범위, 인용 본문을 확인한다.
인용 없는 블록은 공백·구두점·목록 기호·줄바꿈만 허용한다(엄격). 하나라도 어긋나면 답 전체가 근거 전용이고, 검증된 인용이 0개면 중립 보류다.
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
def test_connectors_made_of_space_punctuation_and_list_markers_are_allowed_and_dropped(filler):
    parts = [
        TextPart("가", [cite(0, 0, 1, "구매 절차를 따른다.")]),
        TextPart(filler),
        TextPart("나", [cite(1, 0, 1, "휴가는 팀장에게 신청한다.")]),
    ]

    result = verify(parts, SENT)

    assert result.ok
    assert [block["text"] for block in result.blocks] == ["가", "나"]


@pytest.mark.parametrize("claim", ["그리고 승인합니다", "a", "1", "100원", "10. 항목 설명"])
def test_letters_and_numbers_are_claims_not_connectors(claim):
    parts = [TextPart("가", [cite(0, 0, 1, "구매 절차를 따른다.")]), TextPart(claim)]

    assert verify(parts, SENT).failure == "CITATION_CHECK_FAILED"


def test_connectors_only_means_no_verified_citation_so_the_answer_is_withheld():
    result = verify([TextPart("\n\n"), TextPart(" - ")], SENT)

    assert not result.ok and result.failure == "NO_VERIFIED_CITATION"


def test_no_parts_means_no_verified_citation():
    assert verify([], SENT).failure == "NO_VERIFIED_CITATION"
